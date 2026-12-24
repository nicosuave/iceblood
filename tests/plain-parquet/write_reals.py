# write_reals.py BINARY [BINARY...]: seconds to write columns of 50,000 distinct reals with COPY, for each binary and for DuckDB, and
# whether DuckDB reads the same rows back. Whole and half reals end in 40 zero bits or more, which a weak hash puts in one slot.
import subprocess, sys, tempfile, time, duckdb
con = duckdb.connect()
work = tempfile.mkdtemp(prefix='iceblood-reals-')
ROWS = 3_000_000
bad = False
for x in ['(range % 50000)::double', '(range % 50000)::double / 2', '((range % 50000) * 0.01)::double', '(range % 50000)::float', 'range % 50000']:
    q, line = f'select {x} as x from range({ROWS})', []
    for i, b in enumerate(sys.argv[1:] + [None]):
        out, best = f'{work}/{i}.parquet', 1e9
        copy = f"copy ({q}) to '{out}' (format parquet)"
        for _ in range(3):
            t = time.time()
            if b: subprocess.run([b, '--no-init', copy], check=True, capture_output=True)
            else: con.execute(copy)
            best = min(best, time.time() - t)
        line.append(f'{best:.3f}')
        n = con.execute(f"select count(*) from (select x, count(*) c from '{out}' group by 1 except select x, count(*) from ({q}) group by 1)").fetchall()[0][0]
        rows = con.execute(f"select count(*) from '{out}'").fetchall()[0][0]
        if n or rows != ROWS: bad = True; line.append('DIFFERS')
    print(f'{x:36}', *line, flush=True)
sys.exit(bad)
