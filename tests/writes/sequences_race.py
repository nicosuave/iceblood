"""Sequences that outlast the session, in a folder and in the REST catalog of rest_catalog.py.

    sequences_race.py ICEBLOOD [--seed 1] [--writers 6] [--steps 12] [--rounds 20]

First one session at a time does what DuckDB does with a sequence of the same limits, steps and cycle, and both give the same numbers and the same
refusals, also after they closed and opened again. Then WRITERS sessions take numbers at once: in queries, as the defaults of rows that they insert, in
transactions that commit and that roll back, and in statements that fail. No number may be given twice, a session never gets a smaller one than before,
and the table has exactly the ones that its inserts returned. Needs duckdb, PyIceberg and boto3.
"""
import argparse, collections, importlib.util, os, pathlib, random, shutil, socket, subprocess, sys, tempfile, threading, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "python" / "src"))
p = argparse.ArgumentParser()
p.add_argument("binary")
p.add_argument("--seed", type=int, default=1)
p.add_argument("--writers", type=int, default=6)
p.add_argument("--steps", type=int, default=12)
p.add_argument("--rounds", type=int, default=20)
A = p.parse_args()
os.environ["ICEBLOOD_BINARY"] = os.path.abspath(A.binary)
import duckdb, iceblood

BAD = []


def bad(what):
    BAD.append(what)
    print("BAD", what)


def ask(con, sql):
    """The rows, or the words of the error."""
    try:
        return con.execute(sql).fetchall(), ""
    except (iceblood.Error, duckdb.Error) as e:
        return None, str(e)


def one_session(connect, home, seed):
    R = random.Random(seed)
    file = f"{home}/other-{seed}.db"
    mine, other = connect(), duckdb.connect(file)
    name, told = f"q{seed}", []
    step = R.choice([1, 1, 2, 7, -1, -3])
    least, most = R.choice([(1, 40), (-20, 15), (-30, -2), (None, None)])
    if least is None and step < 0:
        least, most = -500, -1
    limits = "" if least is None else f" MINVALUE {least} MAXVALUE {most} START {R.randint(least, most)}"
    make = f"CREATE SEQUENCE {name} INCREMENT {step}{limits}{R.choice(['', ' CYCLE'])}"
    for con in (mine, other):
        told.append(ask(con, make))
        ask(con, f"CREATE TABLE t{seed} (a INTEGER, id BIGINT DEFAULT nextval('{name}'))")
    for k in range(A.steps * 2):
        n = R.choice([1, 1, 2, 5, 13])
        lo, hi = (least, most) if least is not None else (1, 200)
        sql = R.choice([
            f"SELECT nextval('{name}') FROM range({n})",
            f"SELECT nextval('{name}'), nextval('{name}')",
            f"SELECT setval('{name}', {R.randint(lo, hi)}{R.choice(['', ', true', ', false'])})",
            f"INSERT INTO t{seed} (a) SELECT i FROM range({n}) r(i)",
            f"INSERT INTO t{seed} (a) VALUES (1), (2) RETURNING id",
            f"SELECT count(*), sum(id) FROM t{seed}",
            "again",
        ])
        if sql == "again":
            mine.close(), other.close()
            mine, other = connect(), duckdb.connect(file)
            continue
        a, b = ask(mine, sql), ask(other, sql)
        if (a[0] is None) != (b[0] is None) or a[0] != b[0]:
            bad(f"seed {seed}, {make}, step {k}: {sql}\n  iceblood {a}\n  DuckDB   {b}")
            break
        # What is left of the numbers after an error isn't the same: DuckDB may have worked rows out in another order.
        if a[0] is None:
            for con in (mine, other):
                ask(con, f"SELECT setval('{name}', {lo + 1}, false)")
    mine.close(), other.close()


def writer(connect, k, given, returned, failures):
    R = random.Random(A.seed * 1000 + k)
    con, last = connect(), 0

    def took(rows, into=None):
        nonlocal last
        for (v,) in rows:
            if v <= last:
                bad(f"writer {k} got {v} after {last}")
            last = v
            given.append(v)
            if into is not None:
                into.append(v)

    for _ in range(A.steps):
        n = R.choice([1, 2, 5, 40])
        what = R.choice(["query", "query", "insert", "insert", "values", "commit", "rollback", "fails"])
        if what == "query":
            rows, why = ask(con, f"SELECT nextval('ids') AS v FROM range({n}) ORDER BY v")
        elif what in ("insert", "values"):
            source = f"SELECT {k} FROM range({n})" if what == "insert" else "VALUES " + ", ".join([f"({k})"] * n)
            rows, why = ask(con, f"INSERT INTO t (a) {source} RETURNING id")
            if rows is not None:
                rows.sort()
                took(rows, returned)
                rows = []
        elif what == "fails":
            rows, why = ask(con, f"SELECT nextval('ids') + CASE WHEN i = {n - 1} THEN error('as it should') ELSE 0 END FROM range({n}) r(i)")
            if rows is not None:
                bad(f"writer {k}: no error")
            rows, why = [], ""
        else:
            ask(con, "BEGIN")
            rows, why = ask(con, f"SELECT nextval('ids') AS v FROM range({n}) ORDER BY v")
            more, why_too = ask(con, f"INSERT INTO t (a) VALUES ({k}) RETURNING id") if rows is not None else (None, "")
            _, end = ask(con, what)
            if rows is not None:
                took(rows)
                rows = []
            if more is not None:
                took(more, returned if what == "commit" and not end else None)
            why = why or why_too or end
        if rows is None or why:
            failures[why.split("'")[0][:120]] += 1
        else:
            took(rows)
    con.close()


def many_sessions(connect, called):
    con = connect()
    for sql in ("CREATE SEQUENCE ids", "CREATE TABLE t (a INTEGER, id BIGINT DEFAULT nextval('ids'))"):
        if ask(con, sql)[0] is None:
            sys.exit(f"{sql}: {ask(con, sql)}")
    given, returned, failures = [], [], collections.Counter()
    threads = [threading.Thread(target=writer, args=(connect, k, given, returned, failures)) for k in range(A.writers)]
    since = time.time()
    [t.start() for t in threads], [t.join() for t in threads]
    twice = [v for v, n in collections.Counter(given).items() if n > 1]
    if twice:
        bad(f"{called}: given twice: {sorted(twice)[:20]}")
    kept = sorted(v for (v,) in ask(con, "SELECT id FROM t")[0])
    if kept != sorted(returned):
        bad(f"{called}: the table has {len(kept)} numbers and the inserts returned {len(returned)}")
    after = ask(con, "SELECT nextval('ids')")[0][0][0]
    if given and after <= max(given):
        bad(f"{called}: {after} comes after {max(given)}")
    print(f"{called}: {A.writers} writers took {len(given)} numbers up to {max(given)} in {time.time() - since:.1f} s, {sum(failures.values())} statements gave up", *failures.items(), sep="\n  ")
    con.close()


def main():
    if not all(importlib.util.find_spec(m) for m in ("pyiceberg", "boto3")):
        print("not run: needs PyIceberg and boto3")
        return
    home = tempfile.mkdtemp(prefix="iceblood-sequences-")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, str(HERE / "rest_catalog.py"), str(port), home, "lake"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.makedirs(f"{home}/folder")
    try:
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.05)
        folder = lambda: iceblood.connect(folder=f"{home}/folder", init=False, workers=2)

        def catalog():
            con = iceblood.connect(init=False, workers=2)
            con.execute(f"ATTACH 'lake' AS c (TYPE iceberg, URI 'http://127.0.0.1:{port}')")
            con.execute("CREATE SCHEMA IF NOT EXISTS c.s")
            con.execute("USE c.s")
            return con

        for k in range(A.rounds):
            one_session(folder if k % 4 else catalog, home, A.seed * 100 + k)
        many_sessions(folder, "folder")
        many_sessions(catalog, "catalog")
    finally:
        server.terminate()
        server.wait()
        shutil.rmtree(home, ignore_errors=True)
    print(f"seed {A.seed}: {A.rounds} sequences, {len(BAD)} bad")
    sys.exit(bool(BAD))


main()
