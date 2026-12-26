#!/usr/bin/env python3
"""mutants.py [NAME..]: how many wrong rewrites the oracles find. Each is one change to the engine, built in a throwaway worktree of HEAD
and given to check.py with seeds that no other run uses. ROUNDS (3) is after how many seeds one counts as missed, JOBS (3) as in check.py.

The changes are mistakes that an optimizer can have: a condition of a rewrite left out, a bound off by one, a case forgotten. Some
undo fixes of real bugs. They never go anywhere but the worktree. The unchanged engine runs first, on every seed: what the oracles
report there would count as found for every change."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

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


def ask(build, seed):
    """The oracles that report something."""
    env = {**os.environ, 'QUERIES': os.environ.get('QUERIES', '100'), 'JOBS': os.environ.get('JOBS', '3'), 'SHRINK': '0'}
    env.pop('REFUSED', None)
    p = run(sys.executable, f'{HERE}/check.py', build, str(seed), os.environ.get('DATABASES', '12'), env=env)
    if f'seed {seed}, ' not in p.stdout: raise SystemExit('check.py failed: ' + p.stderr[-2000:])
    return sorted(set(re.findall(r'^#\d+/\d+ (\w+)', p.stdout, re.M)) | ({'tables'} if re.search(r'^#\d+ setup', p.stdout, re.M) else set()))


def seeds(): return range(9001, 9001 + int(os.environ.get('ROUNDS', 3)))


def try_out(name, tree, build):
    what, path, old, new = MUTANTS[name]
    file = f'{tree}/{path}'
    with open(file) as f: text = f.read()
    if text.count(old) != 1: return 'stale', f'{path} has its text {text.count(old)} times'
    with open(file, 'w') as f: f.write(text.replace(old, new))
    try:
        made = run('blood', 'build', 'iceblood.main', '-o', build, cwd=tree)
        if made.returncode: return 'stale', 'does not build: ' + (made.stdout + made.stderr)[-600:]
        for seed in seeds():
            if by := ask(build, seed): return 'found', f'round {seed - 9000}, by {", ".join(by)}'
        return 'missed', ''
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='check the source patterns without building or editing')
    parser.add_argument('names', nargs='*')
    args = parser.parse_args()
    names = args.names or MUTANTS
    for name in names:
        if name not in MUTANTS: parser.error(f'unknown mutation {name}')
    if args.check:
        preflight(SOURCE, names)
        return
    place = tempfile.mkdtemp(prefix='mutants-')
    tree, totals = f'{place}/tree', {}
    subprocess.run(['git', 'worktree', 'add', '-q', '--detach', tree, 'HEAD'], cwd=SOURCE, check=True)
    try:
        preflight(tree, names)
        made = run('blood', 'build', 'iceblood.main', '-o', f'{place}/iceblood', cwd=tree)
        if made.returncode: raise SystemExit(made.stdout + made.stderr)
        for seed in seeds():
            if by := ask(f'{place}/iceblood', seed): raise SystemExit(f'the unchanged engine fails with seed {seed} already, by {", ".join(by)}')
        print('the unchanged engine passes', flush=True)
        for name in names:
            start = time.time()
            how, more = try_out(name, tree, f'{place}/iceblood')
            totals.setdefault(how, []).append(name)
            print(f'{how:6} {name}: {MUTANTS[name][0]}. {more} ({time.time() - start:.0f} s)', flush=True)
    finally:
        subprocess.run(['git', 'worktree', 'remove', '--force', tree], cwd=SOURCE)
        shutil.rmtree(place, ignore_errors=True)
    print(', '.join(f'{len(names)} {how}' for how, names in totals.items()))
    sys.exit('missed' in totals or 'stale' in totals)


if __name__ == '__main__': main()
