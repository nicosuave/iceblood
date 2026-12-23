"""Random changes and compactions, compared with DuckDB after each step, and read by PyIceberg and DuckDB's
Iceberg extension at the end of each table. Then compactions while others write. compact.py ICEBLOOD [SEED]"""
import glob, os, random, shutil, subprocess, sys, tempfile, threading

import duckdb
import duckdb_core_ext_avro
import duckdb_core_ext_iceberg
from pyiceberg.table import StaticTable

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
WAREHOUSE = tempfile.mkdtemp(prefix="iceblood-compact-")
R = random.Random(SEED)
LAYOUTS = ["", "a", "b desc nulls last, a", "bucket(4, a), truncate(2, s)", "day(ts), b", "truncate(10, m) desc", "zorder(a, b)", "hilbert(b, s, ts)", "zorder(m, a, u)", "hilbert(a, b, s, ts, m)"]
PARTS = ["", "bucket(3, a)", "s", "truncate(2, s)", "month(ts)", "bucket(2, s), truncate(500, a)"]


def ice(q, ok=True):
    r = subprocess.run([BIN, "--warehouse", WAREHOUSE, q], capture_output=True, text=True)
    if r.returncode and ok:
        raise SystemExit(f"seed {SEED} FAILED {q}\n{r.stderr}{r.stdout}")
    return r.stdout if r.returncode == 0 else None


def reader():
    d = duckdb.connect()
    for e in (duckdb_core_ext_avro, duckdb_core_ext_iceberg):
        d.execute(f"load '{e.get_extension_load_path()}'")
    return d


def metadata(t):
    return max(glob.glob(f"{WAREHOUSE}/{t}/metadata/v*.metadata.json"), key=lambda p: int(os.path.basename(p)[1:].split(".")[0]))


SUMS = "select count(*), count(a), sum(a), count(b), sum(cast(b * 8 as bigint)), count(s), min(s), max(s), min(ts), max(ts), sum(cast(m * 100 as bigint)), count(u) from {}"


def rows_of(n):
    out = []
    for _ in range(n):
        v = [str(R.randint(-2000, 2000)), str(R.randint(-800, 800) / 8), f"'{R.choice(['x', 'é', 'zz', 'abc'])}{R.randint(0, 9)}'",
             f"timestamp '2024-0{R.randint(1, 6)}-1{R.randint(0, 9)} 0{R.randint(0, 9)}:00:00'", str(R.randint(-9999, 9999) / 100), f"uuid '{R.getrandbits(128):032x}'"]
        out.append("(" + ", ".join("null" if R.random() < 0.08 else x for x in v) + ")")
    return ", ".join(out)


def where():
    return R.choice([f"a % {R.randint(2, 6)} = 0", f"a > {R.randint(-2000, 2000)}", f"b < {R.randint(-100, 100)}", "s like 'x%'", "ts is null", f"m between {R.randint(-99, 0)} and {R.randint(0, 50)}"])


def compaction(t):
    k = R.random()
    if k < 0.2:
        return f"call rewrite_position_delete_files('{t}', options => map('rewrite-all', 'true'))"
    if k < 0.3:
        return f"call rewrite_manifests('{t}')"
    options = {"rewrite-all": R.choice(["true", "true", "false"]), "remove-dangling-deletes": R.choice(["true", "false"])}
    if R.random() < 0.4:
        options["target-file-size-bytes"] = str(R.choice([3000, 8000, 20000]))
    if R.random() < 0.3:
        options |= {"partial-progress.enabled": "true", "partial-progress.max-commits": "3"}
    if R.random() < 0.3:
        options["max-file-group-size-bytes"] = "9000"
    args = [f"'{t}'", "options => map(" + ", ".join(f"'{k}', '{v}'" for k, v in options.items()) + ")"]
    order = R.choice(LAYOUTS)
    if order:
        args.append(f"sort_order => '{order}'")
    if R.random() < 0.2:
        args.append("where => '" + where().replace("'", "''") + "'")
    return f"call rewrite_data_files({', '.join(args)})"


def ids(d, t):
    """Each row's id and the number of the change that last touched it, which compaction has to keep."""
    return d.execute(f"select _row_id, _last_updated_sequence_number, a, b, s from iceberg_scan('{metadata(t)}') order by all").fetchall()


def table(n, steps):
    version, parts = 2 + n % 2, PARTS[n // 2 % len(PARTS)]
    t, d = f"t{n}", reader()
    make = "(a int, b double, s varchar, ts timestamp, m decimal(9, 2), u uuid)"
    ice(f"create table {t} {make}" + (f" partitioned by ({parts})" if parts else "") + f" with ('format-version' = {version})")
    d.execute(f"create table {t} {make}")
    for i in range(steps):
        k = R.random()
        if i < 3 or k < 0.3:
            q = f"insert into {t} values {rows_of(R.randint(1, 120))}"
        elif k < 0.45:
            q = f"delete from {t} where {where()} and a % 3 = {R.randint(0, 2)}"
        elif k < 0.55:
            q = f"update {t} set b = b + 1, s = 'new' where {where()} and a % 5 = {R.randint(0, 4)}"
        else:
            q = compaction(t)
        before = ids(d, t) if version == 3 and q.startswith("call") else None
        ice(q)
        if not q.startswith("call"):
            d.execute(q)
        want = d.execute(SUMS.format(t)).fetchall()
        got = d.execute(SUMS.format(f"iceberg_scan('{metadata(t)}')")).fetchall()
        assert got == want, (SEED, t, parts, q, got, want)
        if before is not None:
            assert ids(d, t) == before, (SEED, t, q, "row ids")
    want = d.execute(f"select * from {t} order by all").fetchall()
    assert d.execute(f"select * from iceberg_scan('{metadata(t)}') order by all").fetchall() == want
    s = StaticTable.from_metadata(metadata(t))
    if version == 2:
        seen = s.scan().to_arrow()
        assert d.execute("select * from seen order by all").fetchall() == want
    ours = ice(f"select a, b, s from {t} order by a, b, s").count("\n") - 1
    assert ours == len(want)


def together(version):
    """Compactions while two others insert and delete."""
    t = f"busy{version}"
    ice(f"create table {t} (a int, w int) with ('format-version' = {version})")
    for w in range(4):
        ice(f"insert into {t} select x + 1000 * {w}, 0 from (values " + ", ".join(f"({i})" for i in range(1000)) + ") v(x)")
    done, lost = [], []

    def write(w):
        for i in range(8):
            q = f"delete from {t} where a % 97 = {i * 2 + w} and w = 0" if i % 2 else f"insert into {t} values ({i}, {w + 1})"
            (done if ice(q, ok=False) is not None else lost).append(q)

    def compact():
        for q in [f"call rewrite_data_files('{t}', sort_order => 'a desc', options => map('rewrite-all', 'true'))", f"call rewrite_position_delete_files('{t}', options => map('rewrite-all', 'true'))"] * 3:
            (done if ice(q, ok=False) is not None else lost).append(q)

    ts = [threading.Thread(target=write, args=(w,)) for w in range(2)] + [threading.Thread(target=compact)]
    for x in ts:
        x.start()
    for x in ts:
        x.join()
    d = reader()
    d.execute(f"create table {t} as select x + 1000 * w as a, 0 as w from range(1000) r(x), range(4) s(w)")
    # Inserts and deletes don't touch the same rows, so their order doesn't matter.
    for q in done:
        if not q.startswith("call"):
            d.execute(q)
    assert d.execute(f"select * from iceberg_scan('{metadata(t)}') order by all").fetchall() == d.execute(f"select * from {t} order by all").fetchall(), (SEED, t)
    print(f"version {version}: {len(done)} statements at once went through, {len(lost)} gave way: {sorted({q.split('(')[0][:40] for q in lost})}")


try:
    for n in range(12):
        table(n, 14)
    for v in (2, 3):
        together(v)
    print("compact: all as expected")
finally:
    shutil.rmtree(WAREHOUSE)
