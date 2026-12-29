# made_arguments.py BIN [SEED [N]]: MIN, MAX and COUNT(DISTINCT) of texts made from columns,
# grouped by their source columns first where few values exist, against DuckDB.
import csv, io, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

B = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
N = int(sys.argv[3]) if len(sys.argv) > 3 else 200
R = random.Random(seed)
c = duckdb.connect()
D = tempfile.TemporaryDirectory()
F = []

for n, (rows, few) in enumerate([(60000, 7), (60000, 300), (20000, 2), (900, 3), (0, 3), (60000, 30000)]):
    F.append(f"{D.name}/r{n}.parquet")
    c.execute(f"select setseed({(seed % 100) / 100})")
    c.execute(f"""copy (select
        i id,
        if(random() < .1, null, (random() * {few} - 1)::int) a,
        if(random() < .1, null, (random() * 9)::int) b,
        case when random() < .1 then null when random() < .1 then '' else 't' || (random() * {few})::int end s,
        if(random() < .1, null, chr(97 + (random() * 5)::int)) u,
        if(random() < .1, null, date '2024-01-01' + (random() * 9)::int) d,
        if(random() < .1, null, timestamp '2024-01-01 00:00:00' + interval ((random() * 12)::int) hour) ts,
        random() < .5 o,
        if(random() < .1, null, (random() * 4)::int::decimal(7, 2)) e,
        case when random() < .2 then -0.0 else (random() * 3)::int::double end f,
        case when random() < .5 then interval '1 day' else interval '24 hours' end iv,
        if(random() < .2, null, (random() * 200 - 100)::int) m,
        if(random() < .3, null, (random() * 9)::int / 4.0) x,
        repeat('w' || i, (random() * 3)::int) w
        from range({rows}) z(i)) to '{F[-1]}' (row_group_size 20000)""")

E = [
    "md5(a::varchar)",
    "sha256(a::varchar)",
    "a::varchar",
    "concat(a, '-', b)",
    "a || '-' || s",
    "s || u",
    "lpad(b::varchar, 4, '0')",
    "lpad(a::varchar, 6, 'x')",
    "md5(concat(a, '-', d))",
    "sha256(ts::varchar)",
    "md5(e::varchar)",
    "concat(d, '/', o)",
    "md5(lpad(b::varchar, 3, '0'))",
    "nullif(md5(a::varchar), md5('1'))",
    "left(md5(a::varchar), case when a = 1 then null else 8 end)",
    "md5(f::varchar)",
    "f::varchar",
    "iv::varchar",
    "md5(iv::varchar)",
    "md5(id::varchar)",
    "md5(s)",
    "concat(a, b, u, d, o)",
]

FILTERS = [
    "",
    " filter (where o)",
    " filter (where b > 2)",
    " filter (where a is not null)",
    " filter (where m > 0)",
    " filter (where false)",
    " filter (where f > 0)",
]

KEYS = ["b", "o", "u", "d", "b % 3", "upper(u)", "f"]

OTHER = [
    "count(*)",
    "count(m)",
    "sum(m)",
    "min(m)",
    "max(w)",
    "avg(m)",
    "sum(e)",
    "avg(e)",
    "sum(x)",
    "avg(x)",
    "count(*) filter (where m > 0)",
    "sum(m) filter (where b = 1)",
    "avg(m) filter (where m > 90)",
    "min(s)",
    "max(d)",
    "count(distinct b)",
    "count(distinct a)",
    "bit_xor(id)",
]

WHERE = ["m > 0", "a is not null", "s <> 't1'", "b < 4", "o", "id % 7 = 0", "id < 0", "id % 2 = 0 and id % 2 = 1", "d > date '2024-01-04'"]


def make_target():
    expr = R.choice(E[:14] if R.random() < 0.8 else E)
    kind = R.choice(["min", "max", "count_distinct"])
    flt = R.choice(FILTERS) if R.random() < 0.35 else ""
    if kind == "count_distinct":
        return f"count(distinct {expr}){flt}"
    return f"{kind}({expr}){flt}"


def gen():
    targets = [make_target() for _ in range(R.choice([1, 1, 2]))]
    others = R.sample(OTHER[:15] if R.random() < 0.85 else OTHER, R.choice([0, 1, 1, 2, 3]))
    aggs = targets + others
    R.shuffle(aggs)
    f = R.choice(F[:3] * 3 + F)
    w = " where " + " and ".join(R.sample(WHERE, R.choice([1, 1, 2]))) if R.random() < 0.4 else ""
    z = R.randrange(12)
    src = f"'{f}'{w}"
    if z == 0:
        src = f"(select p.*, v.vn from '{f}' p join (values (0, 'x'), (1, 'y'), (3, null)) v(vb, vn) on p.b = v.vb) z{w}"
        aggs[0] = R.choice([f"max(md5(concat(vn, '-', a)))", f"count(distinct concat(vn, a))", aggs[0]])
    elif z == 1:
        src = f"(select p.*, v.vn from '{f}' p left join (values (0, 'x'), (1, 'y')) v(vb, vn) on p.b = v.vb) z{w}"
        aggs[0] = f"min(concat(coalesce(vn, 'z'), '-', b))"
    elif z == 2:
        # Force empty input that statistics don't prune away.
        src = f"'{f}' where id % 2 = 0 and id % 2 = 1"

    grouped = R.random() < 0.5
    if grouped:
        ks = R.sample(KEYS, R.choice([1, 1, 2]))
        sel = ", ".join([f"{k} k{i}" for i, k in enumerate(ks)] + [f"{a} v{i}" for i, a in enumerate(aggs)])
        gb = ", ".join(str(i + 1) for i in range(len(ks)))
        q = f"select {sel} from {src} group by {gb}"
        if z == 3:
            q += " having count(*) > 20"
        elif z == 4:
            q += f" order by {len(ks) + 1} desc nulls last, {gb} limit 10"
        elif z == 5:
            q = f"select * from ({q}) where k0 is not null"
    else:
        sel = ", ".join(f"{a} v{i}" for i, a in enumerate(aggs))
        q = f"select {sel} from {src}"
        if z == 3:
            q += " having count(*) > 10"
        elif z == 6:
            q = f"{q} union all {q}"
    return q


def norm_cell(val, is_float):
    if val is None or val == "NULL":
        return "NULL"
    if isinstance(val, bool):
        return str(val).lower()
    if is_float:
        x = "%.8g" % (float(val) * (1 + 1e-11))
        return "0" if x == "-0" else x
    return str(val)


def norm_rows(rows, float_cols):
    return sorted([norm_cell(v, float_cols[i]) for i, v in enumerate(row)] for row in rows)


def run(q, *opts):
    return subprocess.run([B, "--no-init", "--workers", str(1 + len(q) % 4), *opts, q], capture_output=True, text=True)


ok = bad = skip = first = 0
Q = []
for _ in range(N):
    q = gen()
    try:
        res = c.execute(q)
        rows = res.fetchall()
        float_cols = [any(isinstance(r[i], float) for r in rows) for i in range(len(res.description))]
        Q.append((q, norm_rows(rows, float_cols), float_cols))
    except duckdb.Error:
        skip += 1

if not Q:
    print("FAIL: no queries executed")
    sys.exit(1)

with ThreadPoolExecutor(3) as pool:
    ran = list(pool.map(lambda x: (run(x[0]), run(x[0], "--stats") if len(x[0]) % 4 == 0 else None), Q))

for (q, want, float_cols), (r, told) in zip(Q, ran):
    if r.returncode:
        bad += 1
        print("BAD", q, r.stderr[-300:], flush=True)
        continue
    parsed = list(csv.reader(io.StringIO(r.stdout)))[1:]
    got = norm_rows([row or [""] for row in parsed], float_cols)
    first += told is not None and "text arguments of aggregates" in told.stderr
    if got != want:
        bad += 1
        print("BAD", q, [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else:
        ok += 1

print(seed, "ok", ok, "bad", bad, "skipped", skip, "grouped first, of a quarter", first)
if bad or ok == 0 or (N >= 20 and first == 0):
    sys.exit(1)
