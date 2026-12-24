"""wide_join.py BIN [ROWS]: a wide JSON column carried through a CTE, UNION ALL and a left join, and three ways to write it.

    carried    the column goes through everything and is parsed above the join
    early      its fields are extracted in the scans, and only they are carried
    late       only row numbers are carried, and the column is read again for the rows that are left

Each runs with the wide side kept by the left join, looked up by it, looked up from a side with ten times its rows, and
with a CTE that is read twice, and with a filter that keeps every row or 1 in 100. Prints the wall time and peak RSS of
iceblood and DuckDB, and checks that all give the same answer. Makes its Parquet file, 4 KB of JSON a row, in a
temporary directory."""
import os
import subprocess
import sys
import tempfile
import time

binary, rows = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 400_000
folder = tempfile.mkdtemp()
wide, small, many = f'{folder}/wide.parquet', f'{folder}/small.parquet', f'{folder}/many.parquet'
# In a process of its own, as a child's peak RSS starts from its parent's.
MAKE = f"""
    copy (select i as id, i % 100 as part, (hash(i) % 50000)::bigint as k,
                 '{{"kind":"' || (i % 7) || '","amount":' || (hash(i, 1) % 1000) || ',"pad":"' ||
                 string_agg(md5((i * 128 + j)::varchar), '') || '"}}' as doc
          from range({rows}) a(i), range(125) b(j) group by i order by i)
    to '{wide}' (format parquet, row_group_size 20000);
    copy (select i::bigint as k, i % 13 as grp from range(50000) t(i)) to '{small}' (format parquet);
    copy (select i::bigint as k, i % 13 as grp from range({rows * 10}) t(i)) to '{many}' (format parquet)"""
subprocess.run([sys.executable, '-c', 'import duckdb, sys; duckdb.execute("set enable_progress_bar=false"); duckdb.execute(sys.argv[1])', MAKE], check=True)

FIELDS = "json_extract_string(doc, '$.kind') as kind, json_extract_string(doc, '$.amount')::bigint as amount"


def query(way, side, keep):
    column = {'carried': 'doc', 'early': FIELDS, 'late': 'id as at'}[way]
    above = {'carried': f'(select j.*, {FIELDS} from j)', 'early': 'j',
             'late': f"(select j.grp, w.* from j join (select id, {FIELDS} from '{wide}') w on w.id = j.at)"}[way]
    tables = {'kept': f"u left join '{small}' s on s.k = u.k", 'looked up': f"'{small}' s left join u on s.k = u.k",
              # More rows without the column than with it, so that the side with it is what the join holds.
              'held': f"(select * from '{many}') s left join u on s.k = u.k",
              # Read twice, so that the CTE is kept as a table.
              'twice': f"(select k, max(grp) as grp from '{small}' where k in (select k from u) group by k) s join u on s.k = u.k"}[side]
    return f"""
        with base as (select k, part, id, {column} from '{wide}'),
             u as (select * from base where part < 40 union all select * from base where part >= 40 and part < 70
                   union all select * from base where part >= 70),
             j as (select u.*, s.grp from {tables} where (s.grp * 100 + coalesce(u.part, 0)) % {keep} = 0)
        select kind, count(*) as n, sum(amount) as total from {above} t where kind is not null group by kind order by kind"""


def measure(command, stdin=None):
    start = time.time()
    p = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out = p.stdout.read()
    err = p.stderr.read()
    _, status, used = os.wait4(p.pid, 0)
    if status:
        return None, time.time() - start, used.ru_maxrss / 1024, err[-200:]
    return sorted(out.split()[1:]), time.time() - start, used.ru_maxrss / 1024, ''


DUCK = "import duckdb, sys\nduckdb.execute('set enable_progress_bar=false')\nr = duckdb.sql(sys.argv[1]).fetchall()\nprint('header')\nfor x in r: print(*x, sep=',')"
for side in os.environ.get('SIDES', 'kept,looked up,held,twice').split(','):
    for keep in (1, 100):
        answers = set()
        for way in ('carried', 'early', 'late'):
            q = query(way, side, keep)
            for name, command in (('iceblood', [binary, '--no-init', '--workers', '4', *os.environ.get('OPTIONS', '').split(), q]), ('duckdb', [sys.executable, '-c', DUCK, q])):
                got, took, peak, error = measure(command)
                if got is not None: answers.add(tuple(got))
                print(f"{side:9} 1 in {keep:<4} {way:8} {name:9} {took:6.2f} s {peak:7.0f} MB {error}", flush=True)
        if len(answers) != 1: sys.exit(f'the answers differ: {answers}')
subprocess.run(['rm', '-r', folder])
