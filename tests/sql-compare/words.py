# words.py BIN: every word of DuckDB's grammar in every place where a name may stand. We may refuse a word that DuckDB
# takes, which is listed, but never read a query that DuckDB refuses, or read one differently.
import csv, io, subprocess, sys, duckdb
from concurrent.futures import ThreadPoolExecutor

BIN = sys.argv[1]
db = duckdb.connect()
WORDS = sorted({r[0].lower() for r in db.execute('select keyword_name from duckdb_keywords()').fetchall()} | {'anti', 'asof', 'semi', 'positional', 'nearest', 'approx'})
T = "with t(x, y) as (values (1, 'a'), (2, 'b'), (null, 'c')), u(x, z) as (values (2, 'p'), (2, 'q'), (3, 'r'), (null, 's')) "
PLACES = {
    'table alias': T + 'select * from t {} order by all',
    'alias before a join': T + 'select * from t {} join u on t.x = u.x order by all',
    'alias before a join by name': T + 'select * from t {} join u using (x) order by all',
    'alias before a left join': T + 'select * from t {} left join u using (x) order by all',
    'alias before a cross join': T + 'select * from t {} cross join u order by all',
    'alias before a comma': T + 'select * from t {}, u order by all',
    'alias before columns': T + 'select * from t {} (a, b) order by all',
    # So many that a sample is the whole table.
    'alias before a number': T + 'select * from t {} 1000 order by all',
    'alias before where': T + 'select * from t {} where x = 2',
    'alias before a condition': T + 'select * from t {} x = 2 order by all',
    'alias after a join': T + 'select * from t join u {} on t.x = 2 order by all',
    'alias of a query': 'select * from (select 1 a) {}',
    'column alias': T + 'select x {} from t order by all',
    'column alias of a text': T + 'select y {} from t order by all',
    'word before a value': T + "select y {} 'a' from t order by all",
    'word before a type': T + "select x {} double from t order by all",
    'word before a list': T + 'select x {} (1, 2) from t order by all',
    'column alias after as': T + 'select x as {} from t order by all',
    'column': 'select {} from (select 1 as "{}")',
    'column after a dot': 'select a.{} from (select 1 as "{}") a',
    'table': 'with "{}" as (select 1 x) select * from {}',
    'query name': 'with {} as (select 1 x) select * from "{}"',
    'table before a dot': 'select {}.x from (select 1 x) as "{}"',
    'after limit': T + 'select x from t order by 1 limit 2 {}',
    'after order by': T + 'select x from t order by 1 {}',
    'after a union': T + 'select x from t union {} select x from u order by all',
}

# QUALIFY without a window function filters rows, and DEFAULT is a name where it can't be a value.
KNOWN = {('alias before a condition', 'qualify'), ('alias before a number', 'qualify'), ('column', 'default')}


def ours(q):
    p = subprocess.run([BIN, q], capture_output=True, text=True)
    return None if p.returncode else [[v or 'NULL' for v in r] for r in csv.reader(io.StringIO(p.stdout))][1:]


def plain(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)


def number(rows): return [[v[:-2] if v.endswith('.0') else v for v in r] for r in rows]


bad = same = 0
refused = {}
with ThreadPoolExecutor(4) as pool:
    asked = [(place, w, q.replace('{}', w)) for place, q in PLACES.items() for w in WORDS]
    for (place, w, q), got in zip(asked, pool.map(lambda a: ours(a[2]), asked)):
        try: want = [[plain(v) for v in r] for r in db.execute(q).fetchall()]
        except duckdb.Error: want = None
        if got is None and want is not None: refused.setdefault(place, []).append(w)
        elif (place, w) not in KNOWN and got != want and (want is None or number(got) != number(want)):
            bad += 1
            print('BAD', f'{place}: {w}:', q[len(T):] if q.startswith(T) else q, got, want, flush=True)
        else: same += 1
for place, ws in refused.items(): print(f'only DuckDB takes, {place}:', ' '.join(ws))
print('ok', same, 'bad', bad, 'only DuckDB', sum(map(len, refused.values())))
sys.exit(bad > 0)
