# write_lists.py BINARY [BINARY...]: seconds to write lists, maps and structs of strings with COPY, for each binary and for DuckDB, and
# whether DuckDB reads the same rows back. Columns have few distinct strings, over 65,536 (too many for a dictionary), or both.
import subprocess, sys, tempfile, time, duckdb
con = duckdb.connect()
work = tempfile.mkdtemp(prefix='iceblood-lists-')
COLUMNS = {
    'few': "['k' || range % 7, null, '', 'v' || range % 5000]",
    'distinct': '[md5(range::varchar), md5((range + 1)::varchar)]',
    'mixed': "[md5(range::varchar), 'k' || range % 7, null, '', md5((range % 90000)::varchar)]",
    'map': "map {md5((range % 90000)::varchar): [range::varchar], 'z': null}",
    'struct': "{'s': md5((range * 3)::varchar), 'l': [{'t': (range % 80000)::varchar, 'n': range}, null]}",
    'gaps': "case when range % 5 = 0 then null when range % 5 = 1 then [] else ['p' || range] end",
}
bad = False
for name, x in COLUMNS.items():
    q, line = f'select {x} as x from range(1000000)', []
    for i, b in enumerate(sys.argv[1:] + [None]):
        out, best = f'{work}/{i}.parquet', 1e9
        copy = f"copy ({q}) to '{out}' (format parquet)"
        for _ in range(3):
            t = time.time()
            if b: subprocess.run([b, '--no-init', copy], check=True, capture_output=True)
            else: con.execute(copy)
            best = min(best, time.time() - t)
        line.append(f'{best:.3f}')
        ways = [(f"from '{out}'", f'({q})'), (f'({q})', f"from '{out}'")]
        if any(con.execute(f'select count(*) from ({a} except all {c})').fetchall()[0][0] for a, c in ways): bad = True; line.append('DIFFERS')
    print(f'{name:10}', *line, flush=True)
sys.exit(bad)
