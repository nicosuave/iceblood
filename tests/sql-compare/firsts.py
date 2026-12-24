"""firsts.py BIN SEED N [BIN2 ..]: random queries for the first rows of very many partitions, by rank, dense_rank and row_number, and for the
first groups of very many, over 1.5 million rows, against DuckDB. Partitions are numbers, texts, dates, wide or several, with nulls, of one
row, a few or thousands. Some keys are in half of the
rows while most are rare. Order keys have ties, NaN, infinities, -0, nulls first or last. Some runs have little memory."""
import collections, os, random, re, shutil, subprocess, sys, tempfile
import duckdb

BINS, seed, N = [os.path.abspath(x) for x in [sys.argv[1], *sys.argv[4:]]], int(sys.argv[2]), int(sys.argv[3])
R, W, C = random.Random(seed), tempfile.mkdtemp(prefix="firsts-"), duckdb.connect()
ROWS, FEW = 1500000, R.choice([70000, 100000, 400000])
C.execute(f"""create table t as select x::bigint id, (hash(x, 1) % {FEW})::bigint g, case when x % 11 = 0 then null else (hash(x, 2) % {FEW})::int end h, x // {R.choice([3, 12])} s,
  case when x % 13 = 0 then null else 'Kunde ' || hash(x, 3) % {FEW} end t, (case when x % 3 = 0 then hash(x, 4) % 300000 else hash(x, 4) % 5 end)::bigint * 3000000000 k, (hash(x, 5) % 90)::int few,
  date '2000-01-01' + (hash(x, 6) % 4000)::int d, case when x % 999 = 0 then 'nan'::double when x % 998 = 0 then 'inf'::double when x % 997 = 0 then '-inf'::double when x % 10 = 0 then -0.0 when x % 7 = 0 then null else (hash(x, 7) % 41)::double - 20 end f,
  (hash(x, 8) % 7)::int v, case when x % 6 = 0 then null else (hash(x, 9) % 100000)::int - 50000 end m, case when hash(x, 10) % 4 = 0 then '' else 'w' || hash(x, 10) % 300 end w,
  (hash(x, 11) % 90000)::decimal(38, 2) * 1000000000000000000000 big, (hash(x, 12) % 2) = 0 b, md5((x % 900000)::varchar) u,
  case when hash(x, 13) % 10 < 4 then hash(x, 14) % 50 else hash(x, 14) % 5000000 end::bigint hot, case when hash(x, 15) % 5 = 0 then 'heiß ' || hash(x, 16) % 9 else 'kalt ' || hash(x, 16) % 2000000 end warm from range({ROWS}) r(x)""")
C.execute(f"copy t to '{W}/t.parquet' (row_group_size {R.choice([30000, 122880])})")
C.execute("create table u as select range z, range % 5 y from range(90)")
C.execute(f"copy u to '{W}/u.parquet'")
SOURCES = ["t", "t", "(select * from t where few < 60)", "(select * from t where id % 3 = 0 union all select * from t where id % 3 > 0)", "(select t.* from t join u on t.few = u.z where u.y < 4)", "(select * from t where w <> '')", "(select * from t where w = 'w17' or w <> 'w18')"]
PARTS = ["g", "g", "h", "s", "t", "g, few", "h, d", "few, t", "k", "b, h", "big", "u", "d, few", "s, v", "g % 70001", "coalesce(h, -1)", "f, g", "lower(t)", "hot", "hot", "hot, b", "hot - 1, hot", "warm", "warm, few"]
KEYS = ["m", "f", "v", "w", "d", "id", "big", "k", "t", "b", "m % 10", "abs(f)", "-m", "u"]


def ranked():
    part, key, src = R.choice(PARTS), R.choice(KEYS), R.choice(SOURCES)
    f = R.choice(["rank()", "rank()", "row_number()", "row_number()", "dense_rank()"])
    one = lambda k: k + R.choice(["", " desc"]) + R.choice(["", " nulls first", " nulls last"])
    keys = [one(key)] + [one(k) for k in R.sample(KEYS, R.choice([0, 0, 1]))] + (["id"] if f == "row_number()" else [])
    n = R.choice([1, 1, 2, 2, 3, 5, 10, 63, 64, 65, 0, 5000])
    test = R.choice([f"r <= {n}", f"r <= {n}", f"r < {n + 1}", f"r = {max(n, 1)}", f"r between 2 and {n}", f"r <= {n} and v < 5"])
    more = R.choice(["", "", ", count(*) over (partition by %s) c" % part, f", sum(m) over w c", ", lag(id) over (partition by %s order by id) c" % part])
    q = f"select id, v, {f} over w r{more} from {src} t window w as (partition by {part} order by {', '.join(keys)})"
    if "over w c" in more and f != "row_number()": q = q.replace(more, "")
    q = f"select id, r{', c' if ' c ' in q else ''} from ({q}) where {test}"
    if R.random() < .25: q = f"select r, count(*) n, sum(id) s from ({q}) group by r"
    return q, None


def grouped():
    part, src = R.choice(PARTS), R.choice(SOURCES)
    aggs = R.sample(["count(*)", "sum(m)", "avg(m)", "min(m)", "max(id)", "sum(v)", "count(m)", "sum(-v)", "max(f)", "min(w)", "count(distinct v)", "sum(k)", "sum(big)", "max(t)", "sum(m) filter (where b)", "count(*) filter (where v = 1)", "count(distinct w)"], R.choice([1, 2, 3]))
    keys = re.split(r", (?!-1)", part)
    by = [f"{len(keys) + 1}{R.choice([' desc', ' desc', ''])}{R.choice(['', ' nulls first', ' nulls last'])}"]
    if R.random() < .4: by.append(f"{R.randrange(1, len(keys) + len(aggs) + 1)}{R.choice(['', ' desc'])}")
    having = R.choice(["", "", " having count(*) > 2", " having sum(m) < 0", " having max(v) = 3", " having count(*) > 30", " having sum(v) >= 60", " having sum(v) > 9 and count(*) < 9", " having sum(id) > 2000000", " having count(m) >= 4", " having count(distinct v) >= 5", " having count(*) filter (where b) > 5", " having sum(v) filter (where few < 9) > 6"])
    return f"select {', '.join(f'{x} c{i}' for i, x in enumerate(keys + aggs))} from {src} t group by {', '.join(keys)}{having} order by {', '.join(by)}", (R.choice([1, 10, 10, 100, 3000]), R.choice([0, 0, 7, 900]), [int(x.split()[0]) - 1 for x in by])


files = lambda q: re.sub(r"from t( t)?\b", f"from '{W}/t.parquet' t", q).replace("join u", f"join '{W}/u.parquet' u")
bad, seen = 0, collections.Counter()
for i in range(N):
    q, cut = R.choice([ranked, ranked, grouped] if os.environ.get("GROUPS") is None else [grouped])()
    hows = [(b, ["--workers", R.choice(["1", "2", "4", "16"]), "--memory", R.choice(["100000", "100000", "500", "250"]), "--temp", f"{W}/s"]) for b in BINS]
    if os.environ.get("ONLY", str(i)) != str(i): continue
    C.execute(f"create or replace temp table want as select *, row_number() over () zz from ({q})" if cut else f"create or replace temp table want as {q}")
    n = C.execute("select count(*) from want").fetchone()[0]
    for b, how in hows:
        out = f"{W}/out.parquet"
        asked = files(q) + (f" limit {cut[0]} offset {cut[1]}" if cut else "")
        r = subprocess.run([b, "--no-init", *how, f"copy ({asked}) to '{out}'"], capture_output=True, text=True, timeout=400)
        if r.returncode:
            low = "out of memory" in r.stderr
            seen["out of memory" if low else "ERROR"] += 1; bad += not low
            if not low: print("ERROR", os.path.basename(b), how, r.stderr[-300:], i, asked, flush=True)
            continue
        if cut:
            limit, offset, at = cut
            # Groups level at the limit may be any of them: each must be one of all, none twice, and the order keys DuckDB's.
            at = ", ".join(f"c{k}" for k in dict.fromkeys(at))
            d = C.execute(f"""select (select count(*) from (from '{out}' except all select * exclude zz from want)),
              (select count(*) from (select {at} from '{out}' except all select {at} from want where zz > {offset} and zz <= {offset + limit})), (select count(*) from '{out}')""").fetchone()
            same = d == (0, 0, max(0, min(limit, n - offset)))
        else:
            d = C.execute(f"select (select count(*) from (from want except all from '{out}')), (select count(*) from (from '{out}' except all from want)), (select count(*) from '{out}')").fetchone()
            same = d == (0, 0, n)
        seen["same" if same else "DIFFERENT"] += 1
        if not same: bad += 1; print("DIFFERENT", os.path.basename(b), how, d, n, i, asked, flush=True)
if not os.environ.get("KEEP"): shutil.rmtree(W)
print(seed, dict(seen), bad, "bad")
sys.exit(bad > 0)
