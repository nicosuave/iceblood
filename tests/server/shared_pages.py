"""A single engine keeps decompressed pages in its own cache instead of moving them to /dev/shm; once another engine reads the same chunks, they move to /dev/shm so engines share one copy. Only on Linux."""
import contextlib
import glob
import http.client
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

if sys.platform != "linux":
    print("skipped: only on Linux")
    sys.exit(0)

B = sys.argv[1] if len(sys.argv) > 1 else os.environ["ICEBLOOD"]
MB = 1_000_000
try:
    st = os.statvfs("/dev/shm")
    if st.f_bavail * st.f_frsize < 300 * MB:
        print("skipped: /dev/shm too small")
        sys.exit(0)
except OSError:
    print("skipped: no /dev/shm")
    sys.exit(0)


def child_pids(parent_pid):
    out = []
    for stat in glob.glob("/proc/[0-9]*/stat"):
        try:
            pid = int(stat.split("/")[2])
            if int(open(stat).read().rsplit(")", 1)[1].split()[1]) == parent_pid:
                out.append(pid)
        except (OSError, IndexError, ValueError):
            pass
    return sorted(out)


def own_bytes(pid):
    try:
        m = open(f"/proc/{pid}/statm").read().split()
        return (int(m[1]) - int(m[2])) * 4096
    except (OSError, IndexError, ValueError):
        return 0


def shm_pages(server_pid):
    dirs = glob.glob(f"/dev/shm/iceblood-cache-{server_pid}-*")
    if not dirs:
        return 0, 0
    total = files = 0
    for root, _, names in os.walk(dirs[0]):
        for n in names:
            if not n.endswith("-p"):
                continue
            try:
                total += os.path.getsize(os.path.join(root, n))
                files += 1
            except OSError:
                pass
    return total, files


def ask(port, sql):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        c.request("POST", "/v1/query", sql.encode())
        r = c.getresponse()
        body = r.read()
        assert r.status == 200, f"{r.status}: {body[:300]}"
        return body
    finally:
        c.close()


@contextlib.contextmanager
def server(td):
    """A server over the tables in `td`: its process and port."""
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    srv = subprocess.Popen(
        [B, "serve", "--no-init", "--folder", td, "--cache-memory", "400", "--total-memory", "1200", "--queries", "4", "--listen", f"127.0.0.1:{port}"],
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.05)
        yield srv, port
    finally:
        srv.terminate()
        srv.wait()


with tempfile.TemporaryDirectory(prefix="iceblood-shared-pages-") as td:
    # Make an Iceberg table with 4 files (~130 MB uncompressed text, >1 MB compressed per chunk so scans use run_mapped/run_lent).
    r = subprocess.run([B, "--no-init", "--folder", td, "CREATE TABLE t (i BIGINT, url VARCHAR)"], capture_output=True, text=True)
    assert r.returncode == 0, f"create failed: {r.stderr[-300:]}"
    for k in range(4):
        sql = (
            f"INSERT INTO t SELECT i, 'https://example.org/{k}/' || "
            f"md5((i + {k} * 1000000)::varchar) || '/' || md5((i * 7 + {k})::varchar) || '/' || (i % 997) "
            f"FROM range(350000) t(i)"
        )
        r = subprocess.run([B, "--no-init", "--folder", td, sql], capture_output=True, text=True)
        assert r.returncode == 0, f"insert {k} failed: {r.stderr[-300:]}"

    q1 = "SELECT count(*) FROM t WHERE url LIKE '%999%'"

    # Phase 1: one client runs q1 six times. Pages must stay in the single engine's private cache, not move to /dev/shm.
    # An engine is passed over while a client is still reading its answer. On a busy machine the next query can come before
    # the server has seen the end of that and go to a second engine, which rightly shares pages. Then try again with a new server.
    for _ in range(5):
        with server(td) as (srv, port):
            want = None
            for _ in range(6):
                body = ask(port, q1)
                if want is None:
                    want = body
                else:
                    assert body == want, "inconsistent result in single-client phase"
                time.sleep(0.05)
            pids = child_pids(srv.pid)
            priv = sum(own_bytes(pid) for pid in pids)
            pbytes, pfiles = shm_pages(srv.pid)
            print(f"single client: engines={len(pids)} priv={priv / MB:.0f} MB shm_pages={pbytes / MB:.0f} MB ({pfiles}f)")
        if len(pids) == 1:
            break
    assert len(pids) == 1, f"{len(pids)} engines for one client, five times"
    assert pfiles == 0 and pbytes == 0, f"single engine moved {pbytes / MB:.0f} MB ({pfiles} files) to /dev/shm"
    assert priv >= 80 * MB, f"single engine kept only {priv / MB:.0f} MB of decompressed pages"

    with server(td) as (srv, port):
        # Phase 2: concurrent clients read the same table across multiple engines (distinct predicates so twins don't coalesce them).
        # Pages must move to /dev/shm so engines share them.
        errors = []
        qs = [f"SELECT count(*) FROM t WHERE url LIKE '%{900 + i}%'" for i in range(4)]
        wants = [ask(port, q) for q in qs]
        barrier = threading.Barrier(4)
        def worker(idx):
            q, expected = qs[idx], wants[idx]
            barrier.wait()
            for _ in range(8):
                try:
                    got = ask(port, q)
                    if got != expected:
                        errors.append("wrong answer")
                except Exception as e:
                    errors.append(repr(e))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors, errors[:5]
        pbytes2, pfiles2 = shm_pages(srv.pid)
        pids2 = child_pids(srv.pid)
        priv2 = sum(own_bytes(pid) for pid in pids2)
        print(f"multi client:  engines={len(pids2)} priv={priv2 / MB:.0f} MB shm_pages={pbytes2 / MB:.0f} MB ({pfiles2}f)")
        assert pfiles2 > 0 and pbytes2 >= 40 * MB, f"multiple engines shared only {pbytes2 / MB:.0f} MB ({pfiles2} files) in /dev/shm"
