# Random queries whose WITH queries hold constants, in all rows or in each side of a UNION, and are read several times with filters on
# those, against DuckDB.
# Usage: cte_tags.py BIN SEED COUNT
import sys, random, subprocess, duckdb, csv, io
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(seed); C = R.choice; c = duckdb.connect(); bad = ref = own = empty = 0
KIND = {'t': ["'a'", "'b'", "'c'", 'null::varchar', "''", "'A'", "'a '"], 'n': ['0', '1', '2', 'null::int', '-1', '1 + 1', '3 % 2'], 'd': ['0.0::double', '-0.0::double', "'nan'::double", '1.5::double', 'null::double', '1::double'], 'b': ['true', 'false', 'null::boolean']}
def base(): return f"(select i id, i % {C([2, 3, 5])} g, case when i % 4 = 0 then null else i % 3 end v from range({C([0, 1, 7, 40])}) r(i))"
def side(k, prev):
    x = C([base()] * 3 + [p for p, _ in prev])
    if any(x == p for p, _ in prev): cols = C(['id, g, v', 'max(id) id, g, min(v) v', 'id, v g, g v'])
    else: cols = C(['id, g, v'] * 3 + ['max(id) id, g, min(v) v'])
    tag = lambda: C(KIND[k] * 3 + [{'t': "g::varchar", 'n': 'g', 'd': 'g::double', 'b': 'g = 1'}[k]])
    if x in [p for p, q in prev if q == k] and R.random() < .5: tag2 = C(['tag', 'tag', 'coalesce(tag, tag2)', 'tag2'])
    else: tag2 = tag()
    if 'max(' in cols: return f"select {cols}, {'min(' + tag2 + ')' if 'g' in tag2 else tag2} tag, {C(KIND[k])} tag2 from {x} s group by {C(['g', 'g', 'rollup(g)', 'g having count(*) > 1'])}"
    w = C(['', '', '', ' where g > 0', ' where false', ' where id % 2 = 0'])
    return f"select {cols}, {tag2} tag, {tag()} tag2 from {x} s{w}{C(['', '', '', ' order by id, g, v limit 5' if ' g v' not in cols else ''])}"
def query(k, prev):
    r = R.random()
    if r < .1: return f"select id, g, v, {C(KIND[k])} tag, {C(KIND[k])} tag2 from range(3) r(id), (values (1, 2), (0, null)) w(g, v) union all select id + 1, g, v, {C(KIND[k] + ['tag2'])}, tag from NAME where id < 6"
    op = lambda: C(['union all'] * 5 + ['union', 'except', 'intersect', 'union all by name'])
    out = side(k, prev)
    for _ in range(C([0, 1, 1, 1, 2, 3])): out = f"({out}) {op()} ({side(k, prev)})"
    if r > .8: out = f"select *{C(['', ' replace (tag2 as tag, tag as tag2)', ' replace (coalesce(tag, tag2) as tag)'])} from ({out}) z{C(['', ' where tag is not null', ' where tag = tag2'])}"
    return out
def cond(a, k):
    t = f"{a}.{C(['tag', 'tag', 'tag2'])}"; x = C(KIND[k])
    o = [f"{t} {C(['=', '<>', '<', '>=', 'is distinct from', 'is not distinct from'])} {x}", f"{t} is {C(['', 'not '])}null", f"{t} {C(['', 'not '])}in ({x}, {C(KIND[k])})", f"({t} = {x} or {a}.g = 1)", f"not ({t} = {x} and {a}.v > 0)", f"case when {t} = {x} then {a}.id > 2 else {C(['true', 'false', 'null'])} end", f"coalesce({t} = {x}, {C(['true', 'false'])})", f"{a}.tag = {a}.tag2", f"{a}.id > 3", f"({t}, {a}.g) in (({x}, 1), ({x}, 0))"]
    if k == 't': o += [f"{t} like '%a%'", f"lower({t}) = 'a'", f"{t} || 'x' = 'ax'", f"length({t}) = 1"]
    if k == 'n': o += [f"10 / {t} > 2", f"{t} + {a}.g > 1", f"{t} between 0 and 1"]
    if k == 'b': o += [t, f"not {t}"]
    return C(o)
def reader(q, k, n):
    w = lambda a, m=3: ' and '.join(cond(a, k) for _ in range(R.randrange(1, m))); r = R.random()
    if r < .25: return f"select {C(['count(*) c, sum(a.id) s', 'count(*) c, count(a.tag) s', 'max(a.id) c, bool_or(a.tag is null)::int s'])} from {q} a where {w('a')}"
    if r < .6:
        j = C(['join', 'join', 'left join', 'right join', 'full join']); q2 = C([q, q, f'(select * from {q} b where {w("b", 2)})'])
        return f"select count(*) c, sum(a.id) + count(b.tag) s from {q} a {j} {q2} b on a.{C(['id', 'g'])} = b.{C(['id', 'g'])}{C(['', ' and ' + cond('b', k), ' and ' + cond('a', k), ' and a.tag = b.tag'])}{C(['', ' where ' + w('a'), ' where ' + w('b'), ' where ' + cond('a', k) + ' and ' + cond('b', k)])}"
    if r < .7: return f"select count(*) c, sum(a.id) s from {q} a where {C(['', 'not '])}exists (select 1 from {q} b where b.g = a.g and {w('b')}){C(['', ' and ' + cond('a', k)])}"
    if r < .8: return f"select count(*) c, sum(n) s from (select a.tag, a.g, count(*) n, grouping(a.tag) gr from {q} a group by {C(['a.tag, a.g', 'rollup(a.tag, a.g)', 'grouping sets ((a.tag), (a.g), ())'])} having {C(['a.tag is null', 'count(*) > 1', cond('a', k).replace('a.tag2', 'a.tag').replace('a.id', 'count(*)').replace('a.v', 'count(*)')])}) z"
    if r < .9: return f"select count(*) c, sum(x) s from (select a.*, {C(['count(*) over (partition by a.tag)', 'row_number() over (partition by a.tag order by a.id, a.g, a.v, a.tag2)', 'count(a.tag) over ()'])} x from {q} a) a where {w('a')}"
    return f"select (select count(*) from {q} a where {w('a')}) c, (select max(a.id) from {q} a where {w('a')}) s"
for n in range(N):
    qs = []; parts = []
    for i in range(C([1, 1, 2, 3])):
        k = C('ttnndb'); text = query(k, qs); name = f'q{i}'; parts.append(f"{name}{C(['', '', ' as materialized', ' as not materialized']) or ' as'} ({text.replace('NAME', name)})"); qs.append((name, k))
    sel = [reader(*C(qs), n) for _ in range(C([1, 2, 2, 3]))]
    q = f"with recursive {', '.join(parts)} " + ' union all '.join(f"select {i} r, c::double c, s::double s from ({x}) y{i}" for i, x in enumerate(sel))
    try: want = sorted(repr(tuple(None if v is None else float(v) for v in r)) for r in c.execute(q).fetchall())
    except duckdb.Error as e:
        own += 1
        if own < 4: print('OWN', str(e)[:160].replace('\n', ' '), q[:0])
        continue
    x = subprocess.run([B, '--no-init', q], capture_output=True, text=True, timeout=60)
    if x.returncode: ref += 1; print('REFUSED', x.stderr[:150].strip(), '|', q[:1500]); continue
    got = sorted(repr(tuple(None if v == 'NULL' else float(v) for v in r)) for r in list(csv.reader(io.StringIO(x.stdout)))[1:])
    empty += any(', 0.0, ' in r for r in want)
    if got != want: bad += 1; print('BAD', got, want, q)
print(f'{seed}: {N} queries, {bad} bad, {ref} refused, {own} refused by DuckDB, {empty} with a reader without rows')
sys.exit(bool(bad or ref))
