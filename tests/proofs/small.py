#!/usr/bin/env python3
"""Runs queries over every small table and compares each answer with SQLite's.

For each query below, the engine, compiled from this tree, answers it over all tables of a few rows whose values are null or one of
two or three constants. That goes the whole way: binding, the optimizer's rewrites, lowering, scans of Parquet files, joins and
groupings. SQLite answers the same, and the bags of rows must be equal. So for each query it is a proof by exhaustion for these
tables, and says nothing of larger ones. What depends on how large a table is runs a second time on a build whose limits are those of
tests/sql-compare/tiny.sh.

    python3 tests/proofs/small.py [--part NAME] [-k TEXT] [--limits normal|tiny] [--breaks]

It takes about three minutes to build each engine. Needs only the standard library, with SQLite 3.39 or later.
"""
import argparse, collections, itertools, os, pathlib, re, shutil, sqlite3, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))


# ---- tables

def tables():
    """All tables (k BIGINT, x INTEGER, s VARCHAR), as bags of rows, and where the first of each kind is with how many there are."""
    out, places = [], {}
    # Numbers: s says the same as k, so that it can be a key too.
    row = [(k, x, None if k is None else 'ab'[k]) for k in (None, 0, 1) for x in (None, 0, 1)]
    for n in range(4):
        out += itertools.combinations_with_replacement(row, n)
        places[f'numbers{n}'] = (0, len(out))
    # No key is 0 here, as a column that isn't read may look like that. Texts: as long in characters as in bytes or not, and one too long to be told by a number.
    row = [(k, None, s) for k in (None, 1) for s in (None, '', 'ab', 'é', 'more than eight bytes')]
    first = len(out)
    for n in range(4):
        out += itertools.combinations_with_replacement(row, n)
        places[f'texts{n}'] = (first, len(out) - first)
    return out, places


def literal(v, typ):
    return f'null::{typ}' if v is None else f"'{v}'::{typ}" if typ == 'varchar' else f'{v}::{typ}'


def create(i, rows):
    if not rows:
        return f'create table t{i} (k bigint, x integer, s varchar)'
    said = ', '.join(f"({literal(k, 'bigint')}, {literal(x, 'integer')}, {literal(s, 'varchar')})" for k, x, s in rows)
    return f'create table t{i} as select * from (values {said}) v(k, x, s)'


# ---- queries

# Each is (kind of A, kind of B or None, text). A and B are the tables.
def with_cases():
    """A CASE beside a join key, whose condition is known when the query is planned, once a subquery has run, or never."""
    known = ['true', 'false', 'null', '(select count(*) >= 0 from B)', '(select count(*) < 0 from B)', '(select max(k) > 0 from B)']
    asked = ['b.k', 'b.x = b.k', 'a.k = b.k', 'a.k = b.k and a.k = b.x', 'a.x > b.x', 'b.x is null', 'a.k = a.x']
    conds = [f'case when {y} then {c} else {d} end' for y in known for c in asked[1:] for d in ('a.x > 0', 'b.k = b.x', 'null') if c != d]
    conds += [f'case when {y} then {c} else {d} end = {e}' for y in known for c, d, e in [('b.x', 'a.x', 'b.x'), ('a.x', 'b.x', 'b.x'), ('b.k', 'a.k', 'b.x'), ('a.k', 'a.x', 'b.k'), ('b.x', 'null', 'a.k'), ('a.k', 'b.k', 'a.k')]]
    for c in conds:
        for q in ('select a.k, a.x, b.k, b.x from A a, B b where {}', 'select a.k, a.x, b.k, b.x from A a join B b on a.k = b.k where {}',
                  'select a.k, a.x, b.k, b.x from A a left join B b on {}', 'select a.k, a.x, b.k, b.x from A a left join B b on a.k = b.k and {}',
                  'select a.k, a.x, b.k, b.x from A a left join B b on a.k = b.k where {}', 'select a.k, a.x from A a where exists (select 1 from B b where {})',
                  'select a.k, a.x from A a where not exists (select 1 from B b where a.k = b.k and {})', 'select a.k, a.x, b.k, b.x from A a full join B b on a.k = b.k where {}'):
            yield 'numbers1', 'numbers2', q.format(c)


def bounded():
    """HAVING, and other filters over groups, that a grouping is told of."""
    counts = ['count(*)', 'count(x)', 'count(distinct x)', 'sum(x)', 'min(x)', 'max(x)', 'sum(x) filter (where k = 0)', 'count(distinct k + x)', 'min(k + x)']
    asks = ['{} > 1', '{} >= 1', '{} < 1', '{} <= 0', '{} = 1', '{} <> 1', '1 < {}', '{} between 1 and 2', '{} > 0 and {} < 2', '{} is null', 'not {} > 0', '{} > 0 or {} is null', '{} = null', '{} in (0, 2)']
    for c in counts:
        for a in asks:
            h = a.replace('{}', c)
            yield 'numbers3', None, f'select k, {c} from A group by k having {h}'
            yield 'numbers3', None, f'select {c} from A having {h}'
            yield 'numbers3', None, f'select k from A group by k having {h}'
            yield 'numbers3', None, f'select n, k from (select k, {c} n, count(*) m from A group by k) q where {a.replace("{}", "n")} and m < 3'
        for d in counts:
            for op in ('=', '<>', '<', '>='):
                if c < d or op == '<' and c != d:
                    yield 'numbers3', None, f'select k, {c} from A group by k having {c} {op} {d}'
        for q in ('select a.k, {} from A a join (select k kk, x xx from B) b on a.k = b.kk group by a.k having {} > 1', 'select a.k, {} from A a left join (select k kk, x xx from B) b on a.k = b.kk group by a.k having {} = 1',
                  'select b.k, n from (select k, {} n from A group by k) a join B b on n = b.x', 'select b.k, n from (select k, {} n from A group by k having {} > 0) a join B b on n = b.x and a.k = b.k',
                  'select b.k, n from B b left join (select k, {} n from A group by k having {} > 0) a on n = b.x', 'select k from B b where x in (select {} from A group by k having {} < 2)'):
            yield 'numbers2', 'numbers2', q.replace('{}', c)
    texts = ['count(distinct s)', 'count(s)', 'min(s)', 'max(s)', "count(distinct s) filter (where s <> 'ab')", 'sum(length(s))', 'count(distinct length(s))']
    for c in texts:
        for a in asks if 'm' not in c[0] else ["{} > 'ab'", "{} = 'ab'", "{} <= 'more than eight bytes'", "{} <> ''"]:
            for q in ('select k, {} from A group by k having ', 'select {} from A having ', 'select k from A group by k having '):
                yield 'texts3', None, q.replace('{}', c) + a.replace('{}', c)


def together():
    """Aggregates of one table that may take their rows from one scan."""
    wants = ['count(s)', 'count(*)', 'sum(length(s))', 'sum(bytes(s))', 'max(s)', 'count(distinct s)', 'min(length(s))', 'count(k)', 'sum(k)', "count(*) filter (where s = 'ab')", "sum(case when s = '' then 1 else 0 end)"]
    where = ['', ' where k = 1', ' where k >= 1', " where s <> ''", ' where k is null', ' where length(s) = 2']
    for c, d in itertools.product(wants, wants):
        yield 'texts2', None, f'select 1, cast({c} as varchar) v from A union all select 2, cast({d} as varchar) from A'
        yield 'texts2', None, f'select v, w from (select k, {c} v from A group by k) p join (select k kk, {d} w from A group by k) q on k is not distinct from kk'
        yield 'texts2', None, f'select v, w from (select {c} v from A) p, (select s, {d} w from A group by s) q'
        for u, w in itertools.product(where[:4], where):
            if (c, u) != (d, w) and (u or w):
                yield 'texts2', None, f'select 1, cast({c} as varchar) v from A{u} union all select 2, cast({d} as varchar) from A{w}'
        yield 'texts2', None, f'select (select {c} from A), (select {d} from A where k = 1), {c}, {d} from A'


def joined():
    """Joins of every kind with what the planner moves over them."""
    kinds = ['join', 'left join', 'right join', 'full join']
    on = ['a.k = b.k', 'a.k = b.k and a.x = b.x', 'a.k = b.k and a.x < b.x', 'a.k is not distinct from b.k', 'a.k = b.k and b.x = 1', 'a.k = b.k and a.x = 1', 'a.k = b.k or a.x = b.x', 'a.k = b.k and a.x is not distinct from b.x', 'a.k = b.k and b.x is null']
    then = ['', 'where b.k is null', 'where a.x = 1', 'where b.x = 1', 'where b.x is null', 'where a.x is null', 'where a.k = b.x', 'where a.x = b.x or b.x is null', 'where coalesce(a.k, b.k) = 1', 'where a.k = 1', 'where b.x is distinct from 1', 'where not (a.x = b.x)']
    for j, o, w in itertools.product(kinds, on, then):
        yield 'numbers2', 'numbers2', f'select a.k, a.x, b.k, b.x from A a {j} B b on {o} {w}'
    for j, o in itertools.product(kinds, on[:5]):
        for q in ('select count(*), count(a.k), sum(b.x) from', 'select a.k, count(*), count(b.x), sum(a.x) from', 'select b.k, max(a.x), count(distinct b.x) from', 'select distinct a.x, b.x from'):
            g = f' group by {q[7:10]}' if q[8] == '.' else ''
            yield 'numbers2', 'numbers2', f'{q} A a {j} B b on {o}{g}'
    inner = ['b.k = a.k', 'b.k = a.k and b.x = a.x', 'b.k = a.k and b.x > a.x', 'b.k is not distinct from a.k', 'b.x = 1', 'b.k = 1', 'b.k = a.k and b.x is null']
    for n, i in itertools.product(('', 'not '), inner):
        yield 'numbers2', 'numbers2', f'select a.k, a.x from A a where {n}exists (select 1 from B b where {i})'
        yield 'numbers2', 'numbers2', f'select a.k, a.x from A a where a.x = 1 or {n}exists (select 1 from B b where {i})'
        yield 'numbers2', 'numbers2', f'select a.k, a.x from A a where a.x {n}in (select b.x from B b where {i})'
        yield 'numbers2', 'numbers2', f'select a.k, {n}a.x in (select b.x from B b where {i}) from A a'
    for i in inner:
        for c in ('count(*)', 'count(b.x)', 'sum(b.x)', 'max(b.x)', 'coalesce(sum(b.x), 0)'):
            yield 'numbers2', 'numbers2', f'select a.k, (select {c} from B b where {i}) from A a'
            yield 'numbers2', 'numbers2', f'select a.k from A a where a.x = (select {c} from B b where {i})'


KINDS = {'cases': with_cases, 'bounds': bounded, 'shared': together, 'joins': joined}


def queries(part, text):
    seen = {}
    for name, f in KINDS.items():
        if part in name:
            for a, b, q in f():
                if text in q:
                    seen.setdefault((a, b, q), None)
    return list(seen)


# ---- both engines

def for_sqlite(q):
    return re.sub(r'\bbytes\((\w+)\)', r'length(cast(\1 as blob))', q)


def for_iceblood(q):
    return re.sub(r'\bbytes\((\w+)\)', r'octet_length(encode(\1))', q)


def named(q):
    return re.sub(r'\b([AB])\b', lambda m: 't{0}' if m[1] == 'A' else 't{1}', q)


def shown(v):
    return 'NULL' if v is None else str(v)


SAME = {'true': '1', 'false': '0'}


def expected(db, text):
    return ';'.join(sorted('|'.join(map(shown, r)) for r in db.execute(text)))


def in_numbers(said):
    """The engine's answer with 1 and 0 for true and false, as SQLite has them."""
    if 'true' not in said and 'false' not in said:
        return said
    return ';'.join(sorted('|'.join(SAME.get(v, v) for v in r.split('|')) for r in said.split(';')))


def run(driver, asked, rows, places, most=10):
    """The queries with a wrong answer, with the first of each."""
    db = sqlite3.connect(':memory:')
    db.executescript(';'.join(f'create table t{i} (k integer, x integer, s text)' for i in range(len(rows))))
    for i, r in enumerate(rows):
        db.executemany(f'insert into t{i} values (?, ?, ?)', r)
    wrong, refused, count = {}, collections.Counter(), 0
    with tempfile.TemporaryDirectory(dir='/dev/shm' if os.path.isdir('/dev/shm') else None) as d:
        d = pathlib.Path(d)
        (d / 'tables').mkdir()
        (d / 'made').write_text('\n'.join(create(i, r) for i, r in enumerate(rows)))
        lines = [','.join(map(str, places[a] + (places[b] if b else (0, 1)))) + ' ' + named(q) for a, b, q in asked]
        (d / 'asked').write_text('\n'.join(map(for_iceblood, lines)))
        args = [driver, d / 'tables', d / 'made', d / 'asked']
        said = subprocess.run([*args, '0/0'], capture_output=True, text=True).stdout.split('\n')
        if any(x.startswith('error') for x in said):
            sys.exit('\n'.join(said))
        cores = os.cpu_count() or 1
        going = [subprocess.Popen([*args, f'{k}/{cores}'], stdout=open(d / f'out{k}', 'w'), stderr=subprocess.STDOUT) for k in range(cores)]
        for p in going:
            if p.wait():
                print(f'the engine stopped with {p.returncode}')
        texts = [for_sqlite(x.partition(' ')[2]) for x in lines]
        for k in range(cores):
            for line in open(d / f'out{k}'):
                q, i, got = line.rstrip('\n').split(' ', 2) if line[:1].isdigit() else sys.exit(line)
                q, i = int(q), int(i)
                count += 1
                if got.startswith('error'):
                    refused[asked[q][2]] += 1
                    if refused[asked[q][2]] == 1:
                        wrong.setdefault(q, (i, got, ''))
                    continue
                a, b = asked[q][:2]
                (first, n), (second, _) = places[a], places[b] if b else (0, 1)
                t, u = first + i % n, second + i // n
                want = expected(db, texts[q].replace('{0}', str(t)).replace('{1}', str(u)))
                if in_numbers(got) != want and (q not in wrong or wrong[q][0] > i):
                    wrong[q] = (i, got, want, rows[t], rows[u] if b else None)
    total = sum(places[a][1] * (places[b][1] if b else 1) for a, b, _ in asked)
    if count != total:
        sys.exit(f'{count} answers in place of {total}')
    return wrong, count


def build(into, tiny):
    import plans
    plans.copy(into, 'engine', HERE / 'small' / 'driver.blood')
    if tiny:
        limits = [x for x in (ROOT / 'tests/sql-compare/tiny.sh').read_text().splitlines() if x.startswith('sed -i')]
        subprocess.run(['sh', '-ec', '\n'.join(limits)], cwd=into, check=True)
        f = into / 'pkg/engine/id_texts.blood'
        f.write_text(re.sub(r'(?m)^(priv const LEAST_IDS: f64 = ).*', r'\g<1>0.0', f.read_text()))


def seeded(tmp, only):
    """Puts each bug of small/breaks.txt into a copy of the engine. Fails if all answers stay right."""
    rows, places = tables()
    made, missed, total = {}, 0, 0
    import plans
    for part in (HERE / 'small' / 'breaks.txt').read_text().split('\n\n'):
        lines = [x for x in part.splitlines() if x and not x.startswith('#')]
        if not lines or only not in lines[0]:
            continue
        place, limits, which, text = lines[0].split(' ', 3)
        old, _, new = '\n'.join(lines[1:]).partition('\n=>')
        if limits not in made:
            made[limits] = tmp / limits
            made[limits].mkdir()
            build(made[limits], limits == 'tiny')
        f = made[limits] / 'pkg' / place
        whole = f.read_text()
        if whole.count(old) != 1:
            sys.exit(f'{place} has {whole.count(old)} places like: {old}')
        f.write_text(whole.replace(old, new.removeprefix('\n')))
        wrong, _ = run(plans.compile_driver(made[limits], 'engine'), queries(which, text), rows, places)
        f.write_text(whole)
        total += 1
        missed += not wrong
        print(f'{"found" if wrong else "MISSED":8} {place}: {old.strip()[:90]}' + ''.join(f'\n         {queries(which, text)[q][2]}' for q in list(wrong)[:1]), flush=True)
    print(f'{total - missed} of {total} seeded bugs found')
    return 1 if missed else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-k', default='', help='only queries with this text, or seeded bugs with it in their first line')
    ap.add_argument('--part', default='', help=f'only one part: {", ".join(KINDS)}')
    ap.add_argument('--limits', choices=['normal', 'tiny'], help='only one of the two builds')
    ap.add_argument('--driver', help='a driver that is already built')
    ap.add_argument('--most', type=int, default=20, help='how many wrong queries to show')
    ap.add_argument('--breaks', action='store_true', help='check that seeded bugs are found')
    a = ap.parse_args()
    if a.breaks:
        with tempfile.TemporaryDirectory() as tmp:
            return seeded(pathlib.Path(tmp), a.k)
    rows, places = tables()
    asked = queries(a.part, a.k)
    bad = 0
    for limits in [a.limits] if a.limits or a.driver else ['normal', 'tiny']:
        with tempfile.TemporaryDirectory() as tmp:
            if not a.driver:
                import plans
                build(pathlib.Path(tmp), limits == 'tiny')
            wrong, count = run(a.driver or plans.compile_driver(pathlib.Path(tmp), 'engine'), asked, rows, places)
        for q, (_, got, want, *over) in sorted(wrong.items(), key=lambda x: len(asked[x[0]][2]))[:a.most]:
            print(f'{asked[q][2]}\n    over {over}\n    said {got}\n    not  {want}')
        print(f'{limits or a.driver} limits: {len(asked)} queries, {count} answers, {len(wrong)} queries wrong or refused', flush=True)
        bad += len(wrong)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
