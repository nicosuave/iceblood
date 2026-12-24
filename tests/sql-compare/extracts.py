# JSON extractions above joins, which are moved below them, against DuckDB and `--without extracts`. BIN SEED N
# Some documents aren't JSON. A query must fail with them exactly when it does without the rewrite.
from place import TESTS
import sys, random, subprocess, duckdb, csv, io, os
B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; c = duckdb.connect()
D = f'{TESTS}/extracts'
if not os.path.exists(D):
    os.makedirs(D)
    doc = """case when i % 17 = 3 then null when i % 23 = 4 then '[1, 2]' when i % 29 = 5 then 'null' else
        '{"kind":"' || i % 7 || '","n":' || i * 3 % 50 || ',"in":{"a":' || (case when i % 5 = 0 then 'null' else (i % 11)::varchar end) || '},"pad":"' || repeat(md5(i::varchar), 1 + i % 9) || '"}' end"""
    for name, some in (('good', doc), ('bad', f"case when i % 31 = 6 then '{{\"kind\": oops' else {doc} end")):
        c.execute(f"copy (select i id, i * 7 % 40 k, i % 3 g, {some} doc, {doc} other from range(400) t(i)) to '{D}/{name}.parquet' (row_group_size 100)")
    c.execute(f"copy (select i k, i % 4 h, 'w' || i % 5 w from range(5, 60) t(i)) to '{D}/dim.parquet'")


def extract(d):
    x = C([f"json_extract_string({d}, '$.kind')", f"({d}->>'$.n')::int", f"json_extract({d}, '$.in')", f"json_extract_string({d}, '$.in.a')", f"json_exists({d}, '$.in')",
           f"json_type({d}, '$.n')", f"json_array_length({d}, '$.in')", f"coalesce({d}->>'$.kind', '-')", f"case when {d} ->> 'n' > '3' then {d} ->> 'kind' end", f"json_value({d}, '$.n')", f"{d}->>'$.pad'"])
    return x


def query():
    t = f"'{D}/{C(['good', 'good', 'bad'])}.parquet'"; dim = f"'{D}/dim.parquet'"
    src = C([t, t, f"(select * from {t} where g < 2)", f"(select * from {t} where g = 0 union all select * from {t} where g > 0)", f"(select id, k, g, doc::json doc, other from {t.replace('bad', 'good')})",
             f"(select a.* from {t} a join {dim} b on a.k = b.k where b.h < 3)"])
    kind = C(['join', 'join', 'left join', 'right join', 'full join']); f, d = R.sample([f'{src} f', f'{dim} d'], 2)
    s = f"{f} {kind} {d} on f.k = d.k" + C(['', '', ' and f.g < d.h'])
    if R.random() < .25: s += f" {C(['join', 'left join'])} {t.replace('bad', 'good')} f2 on f2.id = f.id"
    where = C(['', '', ' where d.h = 1', ' where f.id % 31 <> 6', ' where f.g + d.h > 2', ' where f.g + d.h is null', " where f.doc ->> 'kind' = '3'"])
    xs = [extract(C(['f.doc', 'f.doc', 'f.other'])) for _ in range(C([1, 2, 3]))]
    if R.random() < .15: xs.append(C(['f.doc', 'length(f.doc)']))
    how = R.random()
    if how < .4: return f"select {', '.join(xs)}, d.w, f.id from {s}{where}"
    if how < .75: return f"select {xs[0]} x, d.w, count(*), {', '.join(f'max({x}::varchar)' for x in xs)} from {s}{where} group by all"
    if how < .85: return f"select {', '.join(f'count({x})' for x in xs)} from {s}{where}"
    if how < .93: return f"select * from (select {xs[0]} x, f.id, d.w from {s}{where}) z order by id, w limit 7"
    return f"select x, count(*) from (select {xs[0]} x, f.g, d.h from {s}{where}) z join {dim} e on e.k = z.g + 5 group by all"


def ours(q, *more):
    r = subprocess.run([B, '--no-init', *more, q], capture_output=True, text=True)
    return ['error', r.stderr[-200:].split('time_us')[0]] if r.returncode else sorted(list(csv.reader(io.StringIO(r.stdout)))[1:])


def norm(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)


ok = bad = failed = 0
for _ in range(N):
    q = query()
    got, plain = ours(q), ours(q, '--without', 'extracts')
    try: want = sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: want = None
    failed += got[:1] == ['error']
    # DuckDB may look at other rows before it drops them.
    same = got[:1] == plain[:1] == ['error'] if 'error' in (got[:1] + plain[:1]) else got == plain and want in (None, got)
    if same: ok += 1
    else: bad += 1; print('BAD', q, '\n  ', str(got)[:300], '\n  ', str(plain)[:300], '\n  ', str(want)[:300], flush=True)
print(seed, 'ok', ok, 'bad', bad, 'failed as they should', failed)
sys.exit(bool(bad) or failed * 2 > N)
