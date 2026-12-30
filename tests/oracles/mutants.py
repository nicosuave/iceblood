#!/usr/bin/env python3
"""mutants.py [--paired] [NAME..]: how many wrong rewrites the oracles find. Each is one change to the engine, built in a throwaway
worktree of HEAD. ROUNDS (3) is after how many seeds one counts as missed, JOBS (3) as in check.py. In paired runs both campaigns run
all rounds. Otherwise the original seeded mix stops at the first round that finds a wrong query answer.

The changes are mistakes that an optimizer can have: a condition of a rewrite left out, a bound off by one, a case forgotten. Some
undo fixes of real bugs. They never go anywhere but the worktree. Findings on the unchanged engine invalidate the experiment."""
import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SOURCE = os.environ.get('SOURCE', ROOT)
EXPR, REWRITE, OUTER = 'pkg/exec/expr.blood', 'pkg/engine/rewrite.blood', 'pkg/engine/outer.blood'
# Name: what is wrong, the file, the text to replace, which stands there once, and the new one.
MUTANTS = {
    'or-rejects-null': ('an OR rejects nulls if one arm does', EXPR, 'for a in e.args { if !rejects_null(a, ids) { return false } }\n            true', 'for a in e.args { if rejects_null(a, ids) { return true } }\n            false'),
    'coalesce-strict': ('coalesce counts as null for a null', EXPR, '| .Cast | .Not | .Call(_) =>', '| .Cast | .Not | .Coalesce | .Call(_) =>'),
    'concat-strict': ('concat counts as null for a null (a real bug)', EXPR, '        .Call(.JoinTexts) => e.args.len() > 0 && spreads_null(e.args[0], ids),\n        .Call(f) if !f.traits().strict => false,\n', ''),
    'factor-absorbs': ('an OR whose arm is what all share keeps its other arms', EXPR, 'if left.len() == 0 { return Ex.all(move common) }', 'if left.len() == 0 { continue }'),
    'implied-part': ('an OR implies something for a table that one arm says nothing about', EXPR, 'if mine.len() == 0 { return .None }', 'if mine.len() == 0 { continue }'),
    'having-rollup': ('HAVING goes below grouping sets', REWRITE, 'if agg.keys.len() == 0 || agg.sets.len() > 0 {', 'if agg.keys.len() == 0 {'),
    'filter-limit': ('a filter goes below LIMIT', REWRITE, 'let whole: bool = limit is .None && offset == 0', 'let whole: bool = offset == 0'),
    'filter-window': ('a filter goes below windows that only some calls partition by', REWRITE, 'let shared: Vec<u64> = equal_below(input, partitioned_by(calls))', 'let shared: Vec<u64> = equal_below(input, if calls.len() == 0 { [] } else { calls[0].partition.clone() })'),
    'filter-anywindow': ('a filter on any column goes below a window with a partition', REWRITE, 'let down: Vec<exec.Ex> = [e.clone() for e in preds if e.within(shared)]\n            let keep: Vec<exec.Ex> = [e.clone() for e in preds if !e.within(shared)]\n            if shared.len() > 0 { down.append_cloned(weaker(keep, shared)) }\n            filter_over(Plan.Window', 'let down: Vec<exec.Ex> = [e.clone() for e in preds if shared.len() > 0 && e.within(input.outputs())]\n            let keep: Vec<exec.Ex> = [e.clone() for e in preds if !e.within(shared)]\n            filter_over(Plan.Window'),
    'left-anti': ('IS NULL above a left join always makes it an anti join', REWRITE, 'right.contains(id) && on.any(|x: exec.Ex| -> bool { drops_nulls(x, [id]) })', 'right.contains(id)'),
    'left-on-filter': ("a left join's condition on its left side filters that", REWRITE, 'if g.hung[i].join.kind != .Semi { continue }', 'if !(g.hung[i].join.kind is .Semi | .Left) { continue }'),
    'anti-on-filter': ("an anti join's condition on its left side filters that", REWRITE, 'if g.hung[i].join.kind != .Semi { continue }', 'if !(g.hung[i].join.kind is .Semi | .Anti) { continue }'),
    'not-in-null': ('NOT IN drops nulls of its right side', REWRITE, 'if j.null_aware { return hung_plainly(rewrite(h.plan, [], columns), move j) }', 'j.null_aware = false'),
    'full-one-side': ('a full join becomes an inner one if one side rejects nulls', OUTER, 'if no_right_only && no_left_only { .Inner }', 'if no_right_only || no_left_only { .Inner }'),
    'full-swapped': ('a full join keeps the wrong side', OUTER, 'if no_right_only { .Some(', 'if no_left_only { .Some('),
    'left-promoted': ('any condition on the right side makes a left join an inner one', OUTER, 'if must.any(|e: exec.Ex| -> bool { drops_nulls(e, ids) }) { at = .Some(i) }', 'if must.any(|e: exec.Ex| -> bool { e.touches(ids) }) { at = .Some(i) }'),
    'never-null': ('a column with a known count of nulls has none', 'pkg/engine/no_nulls.blood', 'tabular.null_count(e, f.id) == .Some(0)', 'tabular.null_count(e, f.id) is .Some(_)'),
    'in-span': ('a list of values reaches only to its last', 'pkg/engine/span.blood', 'hi: std.num.max(o.hi, s.hi)', 'hi: s.hi'),
    'case-true': ('CASE with an arm that always holds gives the next arm', 'pkg/engine/fold.blood', 'last = i * 2 + 1\n            break', 'break'),
    'distinct-part': ('DISTINCT is dropped if some of the keys below are asked for', 'pkg/engine/unique.blood', 'agg.sets.len() == 0 && agg.keys.all(', 'agg.sets.len() == 0 && agg.keys.any('),
    'exists-dropped': ('of two EXISTS the narrower is dropped', 'pkg/engine/coalesced.blood', 'if a == .Semi { w } else { n }', 'if a == .Semi { n } else { w }'),
    'anti-bound': ('NOT EXISTS with an inequality takes the bound of the other end', 'pkg/engine/anti_bounds.blood', 'if side == 0 { f.lo } else { f.hi }', 'if side == 0 { f.hi } else { f.lo }'),
    'null-pages': ('pages with nulls are skipped by IS NULL', 'pkg/scan/unit.blood', 'if r.or_null && (nulls || ci.null_pages[i]) { return true }', ''),
    'null-groups': ('row groups with nulls are skipped by IS NULL', 'pkg/scan/unit.blood', 'if r.or_null && group_nulls(meta, g, k) { return true }', ''),
    'null-keys': ('null keys of a join match', 'pkg/exec/groups.blood', '    if same_nulls { return }\n    for k in ks {', '    if same_nulls || ks.len() > 0 { return }\n    for k in ks {'),
    'top-ties': ('groups that tie with the last of the top are dropped', 'pkg/exec/top_key.blood', 'place_of(r.vals[i], false, k.descending) <= bar }\n        w.idx[m]', 'place_of(r.vals[i], false, k.descending) < bar }\n        w.idx[m]'),
    'twice-moved': ('a key that is there twice is moved twice (a real bug)', 'pkg/exec/worker.blood', 'for i in 0..by.len() { if !all.contains(by[i]) { all.push(by[i]) } }', 'for i in 0..by.len() { all.push(by[i]) }'),
    'nameless-joins': ('joins below a UNION ALL go by what they deliver (a real bug)', 'pkg/engine/plan.blood', '    for p in reg.parts { out.append_copy(p.outputs()) }\n    for h in reg.hung { out.append_copy(h.plan.outputs()) }\n    out', '    out.append_copy(reg.ids)\n    out'),
}


def run(*command, **more): return subprocess.run(command, capture_output=True, text=True, **more)


def ask(build, seed, campaign, cpu_seconds):
    """One check.py process. Read its CPU time, including workers and their engines, separately from the build."""
    env = {**os.environ, 'QUERIES': os.environ.get('QUERIES', '100'), 'JOBS': os.environ.get('JOBS', '3'), 'SHRINK': '0'}
    if campaign != 'default': env['CAMPAIGN'] = campaign
    else: env.pop('CAMPAIGN', None)
    env.pop('REFUSED', None)
    if cpu_seconds is not None: env['CPU_SECONDS'] = str(cpu_seconds)
    with tempfile.TemporaryDirectory(prefix='oracles-report-') as folder:
        report = Path(folder) / 'report.json'
        env['ORACLE_REPORT'] = str(report)
        p = run(sys.executable, f'{HERE}/check.py', build, str(seed), env.get('DATABASES', '12'), env=env)
        try:
            result = json.loads(report.read_text())
            found, counts, cpu = result['findings'], result['counts'], result['cpu_seconds']
            kinds = Counter(f['kind'] for f in found)
            mode = env.get('CAMPAIGN')
            if result['seed'] != seed or result['mode'] != mode: raise ValueError('wrong seed or campaign')
            if p.returncode != int(bool(found)): raise ValueError('exit status disagrees with findings')
            if not math.isfinite(cpu) or cpu < 0: raise ValueError('invalid CPU time')
            if set(kinds) - {'WRONG', 'BROKEN'} or any(kinds[k] != counts.get(k, 0) for k in ('WRONG', 'BROKEN')):
                raise ValueError('finding counts disagree')
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            raise SystemExit(f'check.py failed ({campaign}, seed {seed}, exit {p.returncode}): {e}\n' + (p.stdout + p.stderr)[-2000:]) from e
    return dict(result, seed=seed)


def category(f):
    if f['oracle'] == 'setup' or f['query'] is None: return 'setup'
    if f.get('timeout'): return 'timeout'
    return f['kind'].lower()


def summary(rounds):
    events = Counter(category(f) for r in rounds for f in r['findings'])
    cpu = sum(r['cpu_seconds'] for r in rounds)
    counts = sum((Counter(r['counts']) for r in rounds), Counter())
    status = next((k for k in ('wrong', 'setup', 'timeout', 'broken') if events[k]), 'missed' if counts['compared'] else 'unchecked')
    return dict(status=status, events=dict(events), cpu_seconds=cpu, counts=dict(counts), rounds=rounds)


def describe(result):
    text = f"{result['status']} ({result['cpu_seconds']:.2f} CPU s)"
    for r in result['rounds']:
        for f in r['findings']:
            if category(f) == result['status']:
                query = '' if f['query'] is None else f"/{f['query']}"
                return f"{text}, seed {r['seed']} #{f['database']}{query} {f['oracle']}, {result['events']}"
    return text


def seeds(): return range(9001, 9001 + int(os.environ.get('ROUNDS', 3)))


def measure(build, campaigns, cpu_seconds, control=False):
    rounds = {c: [] for c in campaigns}
    for i, seed in enumerate(seeds()):
        for c in (campaigns if i % 2 == 0 else campaigns[::-1]):
            result = ask(build, seed, c, cpu_seconds)
            rounds[c].append(result)
            if control and result['findings']:
                raise SystemExit(f'the unchanged engine fails in {c}: {describe(summary([result]))}')
        if len(campaigns) == 1 and any(category(f) == 'wrong' for f in result['findings']): break
    results = {c: summary(rs) for c, rs in rounds.items()}
    if control:
        for c, result in results.items():
            if result['status'] == 'unchecked': raise SystemExit(f'no comparisons on the unchanged engine in {c}')
            result['status'] = 'clean'
    return results


def compile_engine(tree, build, dev):
    # A preexisting BLOOD_DB may bind blood to the source of a different checkout.
    # Share the store only across builds in this throwaway worktree.
    env = {**os.environ, 'BLOOD_DB': str(Path(tree).parent / 'store')}
    flags = ['--dev'] if dev else []
    return run('blood', 'build', 'iceblood.main', '-o', build, *flags, cwd=tree, env=env)


def try_out(name, tree, build, campaigns, cpu_seconds, dev):
    _, path, old, new = MUTANTS[name]
    file = f'{tree}/{path}'
    with open(file) as f: text = f.read()
    if text.count(old) != 1: raise SystemExit(f'{path} has its text {text.count(old)} times')
    with open(file, 'w') as f: f.write(text.replace(old, new))
    try:
        made = compile_engine(tree, build, dev)
        if made.returncode: return {'build_error': (made.stdout + made.stderr)[-600:]}
        return measure(build, campaigns, cpu_seconds)
    finally:
        with open(file, 'w') as f: f.write(text)


def preflight(tree, names):
    """Check every substitution before spending a build on the unchanged engine."""
    stale = []
    for name in names:
        _, path, old, _ = MUTANTS[name]
        try: copies = (Path(tree) / path).read_text().count(old)
        except OSError as e:
            stale.append(f'{name}: {e}')
            continue
        if copies != 1: stale.append(f'{name}: {path} has its text {copies} times')
    if stale: raise SystemExit('stale mutations:\n' + '\n'.join(stale))


def totals(results, campaigns):
    built = {name: r for name, r in results.items() if 'build_error' not in r}
    out = {'build_errors': sorted(results.keys() - built.keys())}
    for c in campaigns:
        status = Counter(r[c]['status'] for r in built.values())
        cpu = sum(r[c]['cpu_seconds'] for r in built.values())
        counts = sum((Counter(r[c]['counts']) for r in built.values()), Counter())
        out[c] = {'mutants': dict(status), 'cpu_seconds': cpu, 'counts': dict(counts)}
        print(f"{c}: {dict(status)}, {counts['compared']}/{counts['attempted']} compared, {cpu:.2f} CPU s excluding builds and controls")
    if len(campaigns) == 2:
        pairs = {k: [] for k in ('both', 'random only', 'guided only', 'neither')}
        for name, r in built.items():
            hits = [c for c in campaigns if r[c]['status'] == 'wrong']
            pairs['both' if len(hits) == 2 else hits[0] + ' only' if hits else 'neither'].append(name)
        out['paired'] = pairs
        print('Wrong query results: ' + ', '.join(f'{k} {len(v)}' for k, v in pairs.items()))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='check the source patterns without building or editing')
    parser.add_argument('--dev', action='store_true', help='build both the unchanged engine and mutations with blood build --dev')
    parser.add_argument('--paired', action='store_true', help='run random and guided on the same seeds and builds')
    parser.add_argument('--cpu-seconds', type=float, default=os.environ.get('CPU_SECONDS'),
                        help='CPU budget per database in each round, checked between cases (default CPU_SECONDS)')
    parser.add_argument('--report', type=Path, help='write controls, per-seed counts and mutant outcomes as JSON')
    parser.add_argument('names', nargs='*')
    args = parser.parse_args()
    names = args.names or MUTANTS
    for name in names:
        if name not in MUTANTS: parser.error(f'unknown mutation {name}')
    if args.check:
        preflight(SOURCE, names)
        return
    campaigns = ['random', 'guided'] if args.paired else [os.environ.get('CAMPAIGN', 'default')]
    if campaigns[0] not in ('default', 'random', 'guided'): parser.error('CAMPAIGN must be random or guided')
    if 'REPLAY' in os.environ: parser.error('use check.py directly for REPLAY')
    if args.cpu_seconds is not None and not (0 < args.cpu_seconds < math.inf): parser.error('expected positive finite CPU seconds')
    if not seeds(): parser.error('ROUNDS must be positive')
    if len(set(names)) != len(names): parser.error('duplicate mutation')
    place = tempfile.mkdtemp(prefix='mutants-')
    tree, results = f'{place}/tree', {}
    subprocess.run(['git', 'worktree', 'add', '-q', '--detach', tree, 'HEAD'], cwd=SOURCE, check=True)
    try:
        preflight(tree, names)
        made = compile_engine(tree, f'{place}/iceblood', args.dev)
        if made.returncode: raise SystemExit(made.stdout + made.stderr)
        controls = measure(f'{place}/iceblood', campaigns, args.cpu_seconds, control=True)
        print('the unchanged engine passes: ' + ', '.join(f"{c} {r['cpu_seconds']:.2f} CPU s" for c, r in controls.items()), flush=True)
        for name in names:
            result = results[name] = try_out(name, tree, f'{place}/iceblood', campaigns, args.cpu_seconds, args.dev)
            more = 'build failed: ' + result['build_error'] if 'build_error' in result else ', '.join(f'{c} {describe(r)}' for c, r in result.items())
            print(f'{name}: {MUTANTS[name][0]}. {more}', flush=True)
    finally:
        subprocess.run(['git', 'worktree', 'remove', '--force', tree], cwd=SOURCE)
        shutil.rmtree(place, ignore_errors=True)
    overall = totals(results, campaigns)
    if args.report:
        args.report.write_text(json.dumps(dict(cpu_seconds_per_database=args.cpu_seconds, controls=controls,
                                               results=results, totals=overall), indent=2) + '\n')
    sys.exit(any(overall[c]['mutants'].get('wrong', 0) != len(names) for c in campaigns))


if __name__ == '__main__': main()
