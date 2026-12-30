# full_machine.py BIN: a query that grows past all memory, with the default --memory, fails with `out of memory` before the system
# kills it: on a machine of its own, and where another process has taken a third of the memory. Linux only. Kills the query itself
# if the machine gets down to 2% of its memory, and counts that as a failure.
import re, subprocess, sys, tempfile, time, duckdb

BIN = sys.argv[1]
# No row of `a` and `d` is left. Without the rewrite that sees it (engine/told_sides.blood), the other three readers are joined first: 2,250
# rows a key, to the third power, which the next join builds on.
QUERY = """with q as (select b.id k, b.s s, a.g % 3 y, 'y' tag, 0 n, a.m v from 'FOLDER/t3.parquet' a join 'FOLDER/t2.parquet' b on a.g = b.id)
select count(*), count(distinct a.k), sum(a.v), sum(d.v), min(d.s), max(a.y)
from q a join q b on true join q c on true join q d on true join q z on z.k = a.k and z.tag = 'y'
where a.tag <> 'y' and a.k < 26 and b.tag in ('y', 'x') and b.v > 2 and a.k = b.k and c.tag = 'y' and c.k < 25 and a.k = c.k
  and d.tag <> 'y' and c.k = d.k"""

folder = tempfile.TemporaryDirectory()
duckdb.execute(f"""copy (select i id, i % 4 g, (i % 1000)::decimal(9, 2) m from range(9000) t(i)) to '{folder.name}/t3.parquet';
copy (select i id, md5(i::varchar) s from range(25) t(i)) to '{folder.name}/t2.parquet'""")


def meminfo(what): return int(re.search(rf'{what}:\s+(\d+)', open('/proc/meminfo').read())[1]) // 1024


def run():
    total, low, start = meminfo('MemTotal'), meminfo('MemTotal'), time.time()
    p = subprocess.Popen([BIN, '--without', 'empty', QUERY.replace('FOLDER', folder.name)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    full = False
    while p.poll() is None:
        low = min(low, meminfo('MemAvailable'))
        if low < total // 50:
            full = True
            p.kill()
        time.sleep(0.005)
    said = p.stderr.read().strip().splitlines()[-1:]
    ok = not full and p.returncode != 0 and 'out of memory' in ' '.join(said)
    print('ok' if ok else 'BAD', f'exit {p.returncode}, {low} of {total} MB available at the least, {time.time() - start:.1f} s:', *said)
    return ok


alone = run()
other = subprocess.Popen([sys.executable, '-c', f"b = bytearray(b'x') * ({meminfo('MemTotal')} // 3 << 20); print('taken', flush=True); input()"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
other.stdout.readline()
beside = run()
other.communicate('\n')
sys.exit(0 if alone and beside else 1)
