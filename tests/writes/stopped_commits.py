"""Signals around the moment of a commit: a table keeps all files that it names, and no others are left.

    stopped_commits.py ICEBLOOD [STOPS [SEED]]     needs pyiceberg and boto3 for the catalog

SIGINT and SIGTERM end small INSERT, UPDATE, DELETE and MERGE statements STOPS times (400) at random moments, half of them near the end, where
the commit is. Tables are in a directory and in the REST catalog of rest_catalog.py with files on this machine. After each stop the table has
to have the rows from before or after the statement. In the directory no other data or delete files may be there; a catalog may have made the
commit without the answer having come, so there files may be left.
"""
import os, random, signal, socket, statistics, subprocess, sys, tempfile, time

ICE, STOPS, R = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 400, random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
SQL = {
    "insert": "insert into {t} select range + 1000000, 1 from range(400000)",
    "update": "update {t} set v = v + 1 where id % 3 = 0",
    "delete": "delete from {t} where id % 4 = 1",
    "merge": "merge into {t} m using (select range * 7 id from range(80000)) s on m.id = s.id when matched then update set v = -1 when not matched then insert values (s.id, 5)",
}
bad = 0


def wrong(*what):
    global bad
    bad += 1
    print("WRONG", *what, flush=True)


def try_out(name, more, env, data):
    def run(sql, stop=None):
        p = subprocess.Popen([ICE, "--no-init", "--mode", "csv", *more, sql], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        if stop is not None:
            time.sleep(stop)
            p.send_signal(R.choice([signal.SIGINT, signal.SIGTERM]))
        out, err = p.communicate(timeout=60)
        return p.returncode, out, err

    def state(t):
        code, out, err = run(f"select count(*), sum(id), sum(v) from {t}")
        return out if code == 0 else f"failed: {err[-400:]}"

    def on_disk(): return {os.path.join(a, f) for a, _, fs in os.walk(f"{data}/{t}/data") for f in fs}

    for kind, sql in SQL.items():
        t, seen = f"{name}_{kind}", {"before": 0, "after": 0, "ended": 0}
        make = f"create or replace table {t} with ('format-version' = '{R.choice([2, 3])}') as select range id, range % 10 v from range(400000)"
        if run(make)[0]: wrong(kind, "can't be set up", run(make)[2]); continue
        was, times = state(t), []
        for _ in range(5):
            run(make)
            began = time.perf_counter()
            run(sql.format(t=t))
            times.append(time.perf_counter() - began)
        whole, new = statistics.median(times), state(t)
        run(make)
        for _ in range(STOPS // len(SQL) // 2):
            had = on_disk()
            code, _, err = run(sql.format(t=t), whole * R.choice([R.uniform(0, 1.1), R.uniform(.6, 1.1)]))
            now = state(t)
            if now not in (was, new) or code == 0 and now != new: wrong(name, kind, code, now, was, new, err[-200:]); break
            seen["ended" if code == 0 else "after" if now == new else "before"] += 1
            if name == "folder":
                on = on_disk()
                named = {f.strip().strip('"').removeprefix("file://") for f in run(f"select file_path from {t}.files")[1].splitlines()[1:]}
                if not named or named - on or on - had - named: wrong(name, kind, "missing", sorted(named - on)[:3], "left", sorted(on - had - named)[:3]); break
            if now == new: run(make)
        print(name, kind, f"{whole * 1000:.0f} ms", seen, flush=True)


with tempfile.TemporaryDirectory() as d:
    d = os.path.realpath(d)
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("AWS_", "ICEBERG_", "ICEBLOOD_"))}
    try_out("folder", ["--folder", f"{d}/lake"], clean, f"{d}/lake")
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rest_catalog.py"), str(port), d, "rest"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try: socket.create_connection(("127.0.0.1", port), 1).close(); break
            except OSError: time.sleep(.1)
        try_out("default.rest", [], clean | {"ICEBERG_CATALOG_URI": f"http://127.0.0.1:{port}"}, f"{d}/rest")
    finally:
        server.kill()
        server.wait()
print(f"{bad} wrong")
sys.exit(bad > 0)
