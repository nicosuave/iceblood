"""What commits and maintenance do to a table's metadata. Each part prints what it measured; nothing is asserted.

    metadata_costs.py ICEBLOOD [starve] [manifests] [converge] [clustering]

starve: an UPDATE of one partition while another process appends to a different one.
manifests: how many manifests a filtered SELECT and a one-row DELETE of the same partition read (needs strace).
converge: compactions, one after the other, of two files that are 60% of the target size each.
clustering: a query on one partition before and after rewrite_manifests, on files that were appended in random order,
    with manifests of 8 MB (the default) and of 64 kB.
Tables are made in the temporary directory and removed again.
"""
import os, random, re, subprocess, sys, tempfile, threading, time

ICE = os.path.abspath(sys.argv[1])
PARTS = sys.argv[2:] or ["starve", "manifests", "converge", "clustering"]


def run(d, q, before=()):
    """Milliseconds, whether it worked, and what it printed."""
    t = time.time()
    p = subprocess.run([*before, ICE, "--folder", d, q], capture_output=True, text=True)
    return round((time.time() - t) * 1000), p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr).strip()


def need(d, q):
    ms, ok, out = run(d, q)
    if not ok:
        sys.exit(f"{q}\n{out}")
    return ms, out


def manifests_read(d, q):
    with tempfile.NamedTemporaryFile("r") as f:
        ms, ok, out = run(d, q, ["strace", "-f", "-e", "trace=openat", "-o", f.name])
        if not ok:
            sys.exit(f"{q}\n{out}")
        return len(set(re.findall(r'"([^"]*-m\d+\.avro)", O_RDONLY', f.read())))


def starve(d):
    for k, gap in enumerate((None, 0.5, 0.5, 0.5, 0.2)):
        t = f"s{k}"
        need(d, f"create table {t} (p int, id int, v double) partitioned by (p) with ('format-version' = '3')")
        need(d, f"insert into {t} select 1, i, i from range(6000000) r(i)")
        stop, made = threading.Event(), []

        def append():
            while not stop.is_set():
                made.append(run(d, f"insert into {t} values (2, 1, 1)")[1])
                stop.wait(gap)

        other = threading.Thread(target=append)
        if gap:
            other.start()
        ms, ok, out = run(d, f"update {t} set v = sqrt(v) + 1 where p = 1 and id % 3 = 0")
        stop.set()
        if gap:
            other.join()
        print(f"starve: appends every {gap} s: UPDATE {'worked' if ok else 'failed'} after {ms} ms, {sum(made)} appends", "" if ok else out, flush=True)


def manifests(d):
    need(d, "create table m (p int, id bigint, v double) partitioned by (p) with ('format-version' = '3')")
    for k in range(40):
        need(d, f"insert into m select {k * 1000} + i % 1000, {k} * 100000 + i, i from range(4000) r(i)")
    find, erase = "select count(*) from m where p = 5500 and id = 500500", "delete from m where p = 5500 and id = "
    print("manifests: 40000 files in 40 manifests.",
          "SELECT ms", sorted(need(d, find)[0] for _ in range(5))[2], "manifests read", manifests_read(d, find),
          "| DELETE of one row ms", sorted(need(d, erase + str(500500 + 1000 * i))[0] for i in range(3))[1],
          "manifests read", manifests_read(d, erase + "503500"))


def converge(d):
    need(d, "create table c (id bigint, v double)")
    for i in range(2):
        need(d, f"insert into c select i + {i * 100000}, random() from range(100000) r(i)")
    size = int(need(d, "select max(file_size_in_bytes) from c.files")[1].split("\n")[1])
    for k in range(3):
        out = need(d, f"call rewrite_data_files('c', options => map('target-file-size-bytes', '{size * 100 // 60}'))")[1]
        print(f"converge: run {k + 1}:", *out.split("\n")[1:2])


def clustering(d):
    ask = "select count(*) from {} where p = 500"
    for t, size in (("o", 8 << 20), ("q", 64 << 10)):
        R = random.Random(1)
        need(d, f"create table {t} (p int, id bigint) partitioned by (p) with ('commit.manifest.target-size-bytes' = '{size}')")
        for k in range(120):
            # Four tenths of the days each time, and one row with a day far off.
            days = R.sample(range(1000), 400) + [R.choice([-700000, 700000])]
            need(d, f"insert into {t} select unnest([{', '.join(map(str, days))}]), {k}")
        for when in ("as appended", "after rewrite_manifests"):
            ms = sorted(need(d, ask.format(t))[0] for _ in range(7))[3]
            n = need(d, f"select count(*), sum(length) from {t}.manifests")[1].split("\n")[1]
            print(f"clustering: target {size}, {when}: manifests and bytes {n}, query {ms} ms, manifests read {manifests_read(d, ask.format(t))}", flush=True)
            need(d, f"call rewrite_manifests('{t}')")


for part in PARTS:
    with tempfile.TemporaryDirectory(prefix="iceblood-metadata-") as d:
        {"starve": starve, "manifests": manifests, "converge": converge, "clustering": clustering}[part](d)
