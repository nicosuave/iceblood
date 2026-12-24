"""How far the planner's expected rows are from the real ones, over TPC-H and TPC-DS.

Usage: qerror.py make DIR [SF]        TPC-H and TPC-DS as Iceberg tables in DIR/tpch and DIR/tpcds
       qerror.py run BIN DIR [N]      q-errors by kind of step, and the N worst steps
       qerror.py duckdb [SF]          the same for DuckDB on its own tables, whose sketches cover every column
"""
import collections, duckdb, glob, json, os, re, shutil, site, subprocess, sys

SUITES = ("tpch", "tpcds")


def connect():
    """DuckDB with the extensions of the PyPI packages duckdb-core-ext-tpch and -tpcds."""
    found = [d for s in site.getsitepackages() for d in glob.glob(f"{s}/.duckdb_extensions")]
    return duckdb.connect(config={"extension_directory": found[0]} if found else {})


def make(root, sf):
    from pyiceberg.catalog.sql import SqlCatalog
    for suite in SUITES:
        w = os.path.abspath(f"{root}/{suite}")
        shutil.rmtree(w, ignore_errors=True)
        os.makedirs(w)
        cat = SqlCatalog("x", uri=f"sqlite:///{w}/cat.db", warehouse=f"file://{w}")
        cat.create_namespace("m")
        con = connect()
        con.execute(f"LOAD {suite}; CALL {'dbgen' if suite == 'tpch' else 'dsdgen'}(sf={sf})")
        for (name,) in con.execute("SELECT table_name FROM duckdb_tables()").fetchall():
            rows = con.execute(f"FROM {name}").to_arrow_table()
            t = cat.create_table(f"m.{name}", rows.schema, location=f"file://{w}/{name}")
            t.append(rows)
            meta = f"{w}/{name}/metadata"
            shutil.copy(t.metadata_location.replace("file://", ""), f"{meta}/v1.metadata.json")
            with open(f"{meta}/version-hint.text", "w") as f:
                f.write("1")


STEP = re.compile(r"^   (\S.*?)\s{2,}([\d,]+)\s+([\d,]+)\s+[\d.]+ m?s")


def kind(step):
    if step.startswith("scan"): return "scan"
    if " join " in step: return "join, several keys" if " and " in step else "join, one key"
    if step.startswith("into groups"): return "groups, several keys" if "," in step.split(", aggregates")[0] else "groups, one key"
    return None


def table(errs):
    print(f"{'suite':6} {'step':21} {'n':>4} {'median':>8} {'p90':>9} {'p99':>10} {'max':>11} {'too high':>9}")
    for (suite, k), v in sorted(errs.items()):
        q = sorted(x for x, _ in v)
        at = lambda p: q[min(int(p * len(q)), len(q) - 1)]
        print(f"{suite:6} {k:21} {len(q):4} {at(.5):8.2f} {at(.9):9.1f} {at(.99):10.1f} {q[-1]:11.1f} {sum(h for _, h in v) / len(v):8.0%}")


def run(binary, root, worst):
    errs, bad = collections.defaultdict(list), []
    for suite in SUITES:
        con = connect()
        con.execute(f"LOAD {suite}")
        for nr, sql in con.execute(f"SELECT query_nr, query FROM {suite}_queries()").fetchall():
            out = subprocess.run([binary, "--no-init", "--folder", f"{root}/{suite}", "EXPLAIN ANALYZE " + sql], capture_output=True, text=True)
            if out.returncode:
                print(suite, nr, "failed:", (out.stderr or out.stdout)[-150:].strip())
                continue
            for line in out.stdout.splitlines():
                m = STEP.match(line)
                k = m and kind(m[1])
                if not k: continue
                est, real = (max(int(x.replace(",", "")), 1) for x in m.groups()[1:])
                q = max(est / real, real / est)
                errs[suite, k].append((q, est > real))
                bad.append((q, suite, nr, est, real, m[1]))
    table(errs)
    for q, suite, nr, est, real, step in sorted(bad, reverse=True)[:worst]:
        print(f"{q:10.0f} {suite} Q{nr}: expected {est:,}, got {real:,}: {step[:90]}")


def duck(sf):
    errs = collections.defaultdict(list)
    for suite in SUITES:
        con = connect()
        con.execute(f"LOAD {suite}; CALL {'dbgen' if suite == 'tpch' else 'dsdgen'}(sf={sf})")
        con.execute("SET explain_output = 'all'")
        for nr, sql in con.execute(f"SELECT query_nr, query FROM {suite}_queries()").fetchall():
            todo = json.loads(con.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + sql).fetchall()[-1][1])["operator"]
            while todo:
                n = todo.pop()
                todo += n.get("children", [])
                x = n.get("extra_info", {})
                op = n.get("type", "")
                if "Estimated Cardinality" not in x: continue
                est, real = max(int(x["Estimated Cardinality"]), 1), max(n["intermediate_rows"], 1)
                if "GROUP_BY" in op and "Groups" in x:
                    k = "groups, several keys" if isinstance(x["Groups"], list) and len(x["Groups"]) > 1 else "groups, one key"
                elif op == "HASH_JOIN":
                    k = "join, several keys" if isinstance(x.get("Conditions"), list) and len(x["Conditions"]) > 1 else "join, one key"
                elif "SCAN" in op and "Table" in x: k = "scan"
                else: continue
                errs[suite, k].append((max(est / real, real / est), est > real))
    table(errs)


if sys.argv[1] == "make": make(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else 1)
elif sys.argv[1] == "duckdb": duck(sys.argv[2] if len(sys.argv) > 2 else 1)
else: run(sys.argv[2], sys.argv[3], int(sys.argv[4]) if len(sys.argv) > 4 else 20)
