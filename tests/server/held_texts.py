"""held_texts.py BIN SEED N: grouped long texts (single, multi-key, and CASE/COALESCE keys) in `iceblood serve` against DuckDB with shared
decompressed pages held in place. Covers multiple concurrent clients sharing `/dev/shm` pages, small `--cache-memory` eviction while pages
are mapped, small `--memory` spilling, mid-query cancels, runtime errors, early LIMIT, and verifying that no `/dev/shm` mappings leak."""
import collections
import concurrent.futures
import glob
import http.client
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import duckdb
import pyarrow.ipc as ipc
import pyarrow.parquet as pq

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
N = int(sys.argv[3]) if len(sys.argv) > 3 else 24
IS_LINUX = sys.platform == "linux"

R = random.Random(SEED)
db = duckdb.connect()
db_lock = threading.Lock()
home = tempfile.mkdtemp(prefix="iceblood-srv-held-")

CASE_EXPRS = [
    "case when k = 0 then r else '' end",
    "case when k < 2 then r when k = 3 then 'hit' else null end",
    "case when k < 4 then r end",
    "case when k = 0 then '' when k = 1 then 'hit' else r end",
    "coalesce(r, '')",
    "coalesce(r, 'hit')",
]


def child_pids(parent_pid):
    out = []
    if not IS_LINUX:
        return out
    try:
        for tid in os.listdir(f"/proc/{parent_pid}/task"):
            try:
                for c in open(f"/proc/{parent_pid}/task/{tid}/children").read().split():
                    out.append(int(c))
            except OSError:
                pass
    except OSError:
        pass
    return sorted(set(out))


def shm_pages(server_pid):
    if not IS_LINUX:
        return 0, 0
    total = files = 0
    for d in glob.glob(f"/dev/shm/iceblood-cache-{server_pid}-*"):
        for root, _, names in os.walk(d):
            for name in names:
                if not name.endswith("-p"):
                    continue
                try:
                    total += os.path.getsize(os.path.join(root, name))
                    files += 1
                except OSError:
                    pass
    return total, files


def leaked_shm_maps(server_pid, workers):
    """Mappings of pages and ranges in /dev/shm that shouldn't be there after the last query. Engines keep mappings for the next one, but not of
    files that were removed, once they heard of it, and none of a file more often than workers can have read it at once."""
    if not IS_LINUX:
        return []
    end = time.time() + 5
    while True:
        wrong = []
        for pid in child_pids(server_pid):
            try:
                with open(f"/proc/{pid}/maps") as f:
                    paths = [line.split(None, 5)[5].strip() for line in f if "/dev/shm/iceblood-cache-" in line]
            except OSError:
                continue
            wrong += [p for p in paths if p.endswith("(deleted)")]
            wrong += [f"{n} times {p}" for p, n in collections.Counter(paths).items() if n > workers]
        if not wrong or time.time() > end:
            return wrong
        time.sleep(0.1)


def said(folder):
    """The end of what the server and its engines wrote to stderr, which says why an engine crashed."""
    with open(os.path.join(folder, "stderr"), errors="replace") as f:
        return f.read()[-6000:]


def start_server(extra):
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    folder = tempfile.mkdtemp(prefix="iceblood-srv-folder-", dir=home)
    proc = subprocess.Popen(
        [BIN, "serve", "--no-init", "--allow-paths", "--folder", folder, "--listen", f"127.0.0.1:{port}", *extra],
        stdout=subprocess.DEVNULL,
        stderr=open(os.path.join(folder, "stderr"), "wb"),
    )
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            proc.said = lambda: said(folder)
            return proc, port
        except OSError:
            if proc.poll() is not None:
                raise RuntimeError(f"server exited early: {said(folder)}")
            time.sleep(0.05)
    proc.kill()
    raise RuntimeError("server start timeout")


def ask(port, sql, headers=None, timeout=120):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request("POST", "/v1/query", sql.encode(), headers or {})
        r = c.getresponse()
        body = r.read()
        return r.status, body
    finally:
        c.close()


def rows_of(body):
    t = ipc.open_stream(body).read_all()
    cols = [t.column(i).to_pylist() for i in range(t.num_columns)]
    return [tuple(None if v is None else str(v) for v in row) for row in zip(*cols)]


def clean_duck(rows):
    return [tuple(None if v is None else str(v) for v in row) for row in rows]


def build_files():
    paths = []
    # Four Parquet files with two large plain/dictionary text columns (`s` and `r`, >64 KiB pages) so multi-key and CASE queries share /dev/shm pages.
    specs = [
        (240_000, "hash(i) % 70000", "hash(i + 3) % 50000", 110, False, "zstd"),
        (240_000, "case when hash(i) % 5 = 0 then hash(i + 1) % 40 else i end", "hash(i + 3) % 60000", 100, False, "snappy"),
        (200_000, "hash(i) % 50000", "hash(i + 3) % 40000", 90, ["k", "s"], "lz4"),
        (240_000, "hash(i) % 80000", "case when hash(i) % 4 = 0 then hash(i + 2) % 30 else i end", 120, False, "zstd"),
    ]
    for f, (rows, key, key2, pad, use_dict, codec) in enumerate(specs):
        path = os.path.join(home, f"t{f}.parquet")
        null_pct = R.choice([0, 3])
        empty_pct = R.choice([0, 2, 20])
        prefix = R.choice(["http://", "é/", ""])
        text = (
            f"case when hash(i * 7 + {f}) % 100 < {null_pct} then null "
            f"when hash(i * 11 + {f}) % 100 < {empty_pct} then '' "
            f"else '{prefix}{f}/' || ({key}) || repeat('x', (hash({key} + 1) % {pad + 1})::int) end"
        )
        ref = (
            f"case when hash(i * 13 + {f}) % 100 < {R.choice([0, 3, 10])} then null "
            f"when hash(i * 17 + {f}) % 100 < {R.choice([2, 10, 30])} then '' "
            f"when hash(i * 19 + {f}) % 100 < 5 then 'hit' "
            f"else 'ref/{f}/' || ({key2}) || repeat('y', (hash({key2} + 5) % {pad + 1})::int) end"
        )
        tbl = db.sql(
            f"select i::bigint i, {text} s, {ref} r, (hash(i) % 1000)::int v, (hash(i) % 7)::int k, "
            f"md5((i + {f} * 1000000)::varchar) u from range({rows}) r(i)"
        ).to_arrow_table()
        pq.write_table(
            tbl,
            path,
            compression=codec,
            use_dictionary=use_dict,
            data_page_version="1.0",
            data_page_size=R.choice([120_000, 300_000]),
            row_group_size=R.choice([80_000, 120_000]),
        )
        paths.append(f"'{path}'")
    # Files modified less than 2 s ago are not cached.
    time.sleep(2.2)
    return paths


def make_query(paths, forced_shape=None):
    file = R.choice(paths)
    by = R.choice(["c", "c", "t"])
    where = R.choice(["", "", "", " where s <> ''", " where k < 3", " where v < 50", f" where i > {R.randrange(40_000)}"])
    shape = forced_shape or R.choice(["one", "one", "two", "three", "case", "case_q39", "mixed"])
    extra_sel = ""
    if shape == "one":
        key = R.choice(["s", "s", "s", "u"])
        k_cols = [(key, "k0")]
        extra_sel = R.choice(["", "1 one, "])
    elif shape == "two":
        k_cols = [("s", "k0"), (R.choice(["r", "u"]), "k1")]
    elif shape == "three":
        k_cols = [("s", "k0"), ("r", "k1"), ("u", "k2")]
    elif shape == "case":
        k_cols = [(R.choice(CASE_EXPRS), "k0")]
    elif shape == "case_q39":
        k_cols = [("k", "k0"), (R.choice(CASE_EXPRS), "k1"), ("s", "k2")]
    else:
        k_cols = [(R.choice(CASE_EXPRS), "k0"), ("s", "k1"), ("lower(u)", "k2")]
    sel_keys = ", ".join(f"{e} as {a}" for e, a in k_cols)
    grp_keys = ", ".join(a for _, a in k_cols)
    extra_agg = R.choice(["", ", max(i) m", ", count(s) cs"])
    groups = f"select {extra_sel}{sel_keys}, count(*) c, sum(v) t{extra_agg} from {file}{where} group by {grp_keys}"
    having = R.choice(["", "", f" having count(*) > {R.choice([1, 2])}"])
    tie = R.choice(["", ", " + ", ".join(f"{a} nulls last" for _, a in k_cols), ", " + ", ".join(f"{a} nulls last" for _, a in k_cols)])
    lim = R.choice([1, 10, 10, 100])
    q = f"{groups}{having} order by {by} desc nulls last{tie} limit {lim}"
    return q, groups, k_cols, by, extra_sel != "", tie == ""


def check_answer(got, want, groups, k_cols, by, has_one, has_ties):
    if got == want or not has_ties:
        return got == want
    at = 1 if has_one else 0
    nk = len(k_cols)
    col = at + nk + (0 if by == "c" else 1)
    if len(got) != len(want) or [r[col] for r in got] != [r[col] for r in want]:
        return False
    if len(set(r[at : at + nk] for r in got)) != len(got):
        return False
    with db_lock:
        db.execute("create or replace temp table got (" + ", ".join(f"g{j} varchar" for j in range(nk)) + ")")
        db.executemany("insert into got values (" + ", ".join(["?"] * nk) + ")", [r[at : at + nk] for r in got])
        cond = " and ".join(f"cast({k_cols[j][1]} as varchar) is not distinct from got.g{j}" for j in range(nk))
        full = set(clean_duck(db.execute(f"select g.* from ({groups}) g where exists (select 1 from got where {cond})").fetchall()))
    return all(r in full for r in got)


ok = bad = 0
try:
    paths = build_files()
    # Always include at least one of every shape (single, two text keys, three keys, CASE, Q39 CASE+key, mixed).
    guaranteed = ["one", "two", "three", "case", "case_q39", "mixed"]
    queries = []
    for idx in range(max(N, len(guaranteed))):
        shape = guaranteed[idx] if idx < len(guaranteed) else None
        q, groups, k_cols, by, has_one, has_ties = make_query(paths, forced_shape=shape)
        want = clean_duck(db.execute(q).fetchall())
        queries.append((q, groups, k_cols, by, has_one, has_ties, want))

    # Phase 1: Multi-client server sharing /dev/shm pages across engines + cancels + errors + early LIMIT.
    srv, port = start_server(["--workers", "2", "--queries", "4", "--cache-memory", "300", "--memory", "600"])
    try:
        # Warm multiple engines concurrently on the same files with distinct limits (so twins don't coalesce them)
        # so both `s` and `r` pages move into /dev/shm.
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            for p in paths[:2]:
                for _ in range(4):
                    futs = [
                        ex.submit(ask, port, f"select s, r, count(*) c from {p} group by s, r order by c desc, s nulls last, r nulls last limit {10 + i}")
                        for i in range(4)
                    ]
                    for fu in futs:
                        st, _ = fu.result()
                        assert st == 200, f"warmup failed: {st}"

        if IS_LINUX:
            pbytes, pfiles = shm_pages(srv.pid)
            assert pfiles > 0 and pbytes > 0, f"expected shared /dev/shm pages, got {pbytes} bytes ({pfiles} files)"

        # Concurrent DuckDB-checked random queries across 4 clients.
        def run_one(item):
            q, groups, k_cols, by, has_one, has_ties, want = item
            st, body = ask(port, q)
            if st != 200:
                return False, f"HTTP {st}: {body[:200]}"
            got = rows_of(body)
            if not check_answer(got, want, groups, k_cols, by, has_one, has_ties):
                return False, f"mismatch on {q}: got={got[:2]} want={want[:2]}"
            return True, ""

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            for passed, msg in ex.map(run_one, queries):
                if passed:
                    ok += 1
                else:
                    bad += 1
                    print("BAD phase1", msg, srv.said(), flush=True)

        # Early LIMIT without ORDER BY (two held text columns).
        st, _ = ask(port, f"select s, r, count(*) from {paths[0]} group by s, r limit 5")
        assert st == 200, f"early LIMIT failed: {st}"

        # Runtime error mid-scan while text columns are held (cast failure on another column).
        st, _ = ask(port, f"select s, r, count(*) from {paths[0]} where cast(u as bigint) > 0 group by s, r limit 10")
        assert st != 200, "expected cast error mid-scan"

        # Runtime error in a CASE condition on a held key must still fail cleanly without leaking mappings.
        st, _ = ask(port, f"select case when 1 // k > 0 then r else '' end as src, s, count(*) c from {paths[0]} group by src, s order by c desc limit 5")
        assert st != 200, "expected division-by-zero error in CASE condition"

        # Mid-query cancels while reading shared mapped pages (multi-key + CASE).
        heavy_qs = [
            f"select s, r, count(*) c from {paths[0]} group by s, r order by c desc limit 10",
            f"select k, case when k < 3 then r else '' end as src, s, count(*) c from {paths[0]} group by 1, 2, 3 order by c desc limit 10",
        ]
        for i in range(4):
            qid = f"held-cancel-{SEED}-{i}"
            sql = heavy_qs[i % len(heavy_qs)]
            def fire(q_id=qid, q_sql=sql):
                try:
                    ask(port, q_sql, {"Iceblood-Query-Id": q_id})
                except OSError:
                    pass
            th = threading.Thread(target=fire)
            th.start()
            time.sleep(0.005 + i * 0.01)
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            try:
                c.request("DELETE", f"/v1/query/{qid}")
                c.getresponse().read()
            finally:
                c.close()
            th.join(timeout=15)

        # Verify server still returns exact answers and leaks no /dev/shm mappings.
        for idx in range(min(3, len(queries))):
            passed, msg = run_one(queries[idx])
            if not passed:
                bad += 1
                print("BAD post-cancel", msg, flush=True)
        leaked = leaked_shm_maps(srv.pid, 2)
        assert not leaked, f"leaked {len(leaked)} /dev/shm mappings after phase 1, such as {leaked[0]}"
    finally:
        srv.terminate()
        srv.wait(timeout=15)

    # Phase 2: Eviction while pages are held (tiny --cache-memory) + spilling (tiny --memory).
    srv2, port2 = start_server(["--workers", "2", "--queries", "3", "--cache-memory", "35", "--memory", "45"])
    try:
        evict_items = queries[: max(10, N // 2)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            futs = [ex.submit(ask, port2, item[0]) for item in evict_items]
            for item, fu in zip(evict_items, futs):
                q, groups, k_cols, by, has_one, has_ties, want = item
                st, body = fu.result()
                if st != 200:
                    bad += 1
                    print("BAD phase2", st, body[:200], srv2.said(), flush=True)
                    continue
                got = rows_of(body)
                if check_answer(got, want, groups, k_cols, by, has_one, has_ties):
                    ok += 1
                else:
                    bad += 1
                    print("BAD phase2 mismatch", q, got[:2], want[:2], flush=True)
        leaked2 = leaked_shm_maps(srv2.pid, 2)
        assert not leaked2, f"leaked {len(leaked2)} /dev/shm mappings after phase 2 (eviction + spill), such as {leaked2[0]}"
    finally:
        srv2.terminate()
        srv2.wait(timeout=15)
finally:
    shutil.rmtree(home, ignore_errors=True)

print(f"{SEED} ok {ok} bad {bad}")
sys.exit(bad > 0)
