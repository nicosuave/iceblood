"""tpch.py LABEL=BIN ...: TPC-H SF1, which no profile was trained on, in turns."""
import os, re, subprocess, sys, tempfile
import duckdb
D = os.path.join(tempfile.gettempdir(), 'tpch1').replace('\\', '/'); os.makedirs(D + '/none', exist_ok=True)
db = duckdb.connect()
try: db.execute('load tpch')
except Exception:
    import importlib.util, glob, site
    db = duckdb.connect(config={'allow_unsigned_extensions': 'true'})
    found = [f for s in site.getsitepackages() for f in glob.glob(s + '/**/tpch.duckdb_extension', recursive=True)]
    db.execute(f"load '{found[0]}'" if found else 'install tpch; load tpch')
db.execute('call dbgen(sf = 1)')
T = [r[0] for r in db.execute('select table_name from duckdb_tables()').fetchall()]
for t in T: db.execute(f"copy {t} to '{D}/{t}.parquet'")
bins = [b.split('=', 1) for b in sys.argv[1:]]
for n, q in db.execute('select query_nr, query from tpch_queries()').fetchall():
    q = q.strip().rstrip(';')
    w = ', '.join(f"{t} as (from '{D}/{t}.parquet')" for t in T if re.search(rf'\b{t}\b', q))
    m = re.match(r'(?i)with\b', q); q = f'with {w}, {q[4:]}' if m else f'with {w} {q}'
    ms = {l: [] for l, _ in bins}
    for turn in range(3):
        for l, b in bins[turn:] + bins[:turn]:
            p = subprocess.run([b, '--no-init', '--folder', D + '/none', '--workers', '4', '--repeat', '7', q], capture_output=True, text=True, encoding='utf8')
            found = [int(x) / 1000 for x in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)][1:]
            if p.returncode or not found: print('FAILED', n, l, p.stderr[-200:]); continue
            ms[l] += found
    print('T', n, *(f'{l}={sorted(v)[len(v) // 2]:.2f}' for l, v in ms.items() if v), sep='\t', flush=True)
