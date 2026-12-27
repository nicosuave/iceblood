"""null_columns.py BIN [SEED [N [S3SIM]]]: Parquet files of one glob in which some columns have the type of nulls, as pyarrow and pandas write a column without any value,
against DuckDB. The others have numbers, texts, times, lists, maps and structs for it. N sets of files, each read by several queries, in several orders of the files, with and without
union_by_name. Where the first has only nulls and another has values, DuckDB refuses files or leaves values out. iceblood may refuse them too, or answer
as DuckDB does with union_by_name: no value may be left out. One set in five has 70 files, of which only the first is looked at while planning. With a path to s3sim iceblood reads all from a simulated S3."""
import os, random, re, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq
from remote import Sim

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 40
rng = random.Random(seed)
con = duckdb.connect()
folder = tempfile.TemporaryDirectory(prefix='iceblood-nulls-')
sim = Sim(sys.argv[4], os.path.dirname(folder.name)) if len(sys.argv) > 4 else None
if sim:
    os.environ.update(AWS_ENDPOINT_URL=f'http://127.0.0.1:{sim.port}', AWS_ACCESS_KEY_ID='x', AWS_SECRET_ACCESS_KEY='y', AWS_REGION='us-east-1', NO_PROXY='127.0.0.1', no_proxy='127.0.0.1')

S = pa.struct([('a', pa.string()), ('b', pa.list_(pa.int64()))])
TYPES = {'i': (pa.int32(), lambda: rng.randrange(99)), 'g': (pa.int64(), lambda: rng.randrange(1 << 40)), 't': (pa.string(), lambda: f't{rng.randrange(9)}'), 'd': (pa.float64(), lambda: rng.randrange(99) / 4),
         'b': (pa.bool_(), lambda: rng.random() < .5), 'y': (pa.date32(), lambda: rng.randrange(20000)), 'n': (pa.decimal128(30, 0), lambda: rng.randrange(99)),
         'l': (pa.list_(pa.int64()), lambda: [rng.choice([None, 1, 2]) for _ in range(rng.randrange(3))]), 's': (S, lambda: {'a': rng.choice([None, 'x']), 'b': rng.choice([None, [], [1, 2]])}),
         'm': (pa.map_(pa.string(), pa.int64()), lambda: [('p', 1)][:rng.randrange(2)]), 'v': (pa.list_(S), lambda: [{'a': 'q', 'b': None}] * rng.randrange(3))}


def write(path, first, many):
    n, cols = rng.choice([1, 5] if many else [1, 5, 3000]), {}
    cols['id'] = pa.array(range(first, first + n), pa.int64())
    for c, (t, make) in TYPES.items():
        how = rng.random()
        if how < (.97 if many else .45):
            cols[c] = pa.nulls(n)
        elif how < .6 and c in 'lsv':
            # Null further in: a list of nulls, a struct with a field of nulls.
            cols[c] = {'l': lambda: pa.array([[None]] * n, pa.list_(pa.null())), 's': lambda: pa.array([{'a': None, 'b': [3]}] * n, pa.struct([('a', pa.null()), ('b', pa.list_(pa.int64()))])),
                       'v': lambda: pa.array([[{'a': None, 'b': None}]] * n, pa.list_(pa.struct([('a', pa.null()), ('b', pa.null())])))}[c]()
        else:
            cols[c] = pa.array([None if rng.random() < .2 else make() for _ in range(n)], t)
    pq.write_table(pa.table(cols), path, row_group_size=rng.choice([2, 1000]) if n < 9 else 1000)
    return first + n


def plain(v):
    return re.sub(r"['\"\s]", '', 'NULL' if v is None else str(v)).lower()


def ours(q):
    if sim:
        q = q.replace(folder.name, f's3://{os.path.basename(folder.name)}')
    ran = subprocess.run([binary, '--no-init', '--mode', 'tabs', '--workers', str(rng.choice([1, 4])), q], capture_output=True, text=True)
    return None if ran.returncode else sorted([plain(v) for v in line.split('\t')] for line in ran.stdout.split('\n')[1:-1]), ran.stderr[:300]


def theirs(q):
    try:
        names = [d[0] for d in con.execute(q).description]
        return sorted([plain(v) for v in row] for row in con.execute(f"select {', '.join(f'{chr(34)}{n}{chr(34)}::varchar' for n in names)} from ({q})").fetchall()), ''
    except duckdb.Error as e:
        return None, str(e)[:300]


bad = same = refused = more = other = 0
for r in range(rounds):
    os.makedirs(f'{folder.name}/{r}')
    at, files = 0, [f'{folder.name}/{r}/{i}.parquet' for i in range(70 if r % 5 == 4 else rng.choice([2, 2, 3, 5]))]
    for f in files:
        at = write(f, at, len(files) > 64)
    for _ in range(6):
        rng.shuffle(files)
        union = rng.random() < .7
        source = f"read_parquet({files}{', union_by_name = true' if union else ''})"
        c, d = rng.sample(sorted(TYPES), 2)
        q = rng.choice([f'select id, {c}, {d} from {source}', f'select id, {c} from {source} where {c} is null', f'select count(*), count({c}), count({d}) from {source}',
                        f'select id, {c} from {source} where {d} is not null', f'select {c}, count(*) many from {source} group by all', f'select distinct {c} from {source}', f'select count({c}) n from {source}', f'select max({c}) x from {source}' if c not in 'lsvm' else f'select count(distinct {c}) n from {source}',
                        f'select count(l[1]) x, count(s.a) y, count({c}) n from {source}', f'select count({c}) n from (select * from {source}) where {d} is null',
                        f'select distinct * exclude (id) from (select id, {c}, {d} from {source})', f'select max(columns(\'^{c}$\')) x from {source}' if c not in 'lsvm' else f'select count(columns(\'^{c}$\')) n from {source}',
                        f'select count(two) n, count(one) m from (select * from {source}) z(one, two)', f'select count(*) n from {source} natural join (select id, {c} from {source}) z',
                        f'with w as (select * from {source}) select count(a.{c}) x, count(b.{d}) y from w a join w b using (id)', f'select id, row_number() over (order by {c}, id) n, count({c}) over () m from {source}' if c not in 'lsvm' else f'select id from {source} where {c} is not null',
                        f'select {c} is null k, count({d}) n from {source} group by 1', f'select min({d}) x, max({c}) y from {source} where id > 2' if {c, d} <= set('igtdyn') else f'select id, {d} from {source} where id % 2 = 0',
                        f'select id, s.b sb, {c} from {source} where s.a is null'])
        (a, x), (b, y) = ours(q), theirs(q)
        if b is None and a is None:
            refused += 1
        elif a == b:
            same += 1
        elif a is not None and not union:
            # DuckDB itself folds `l[1]` of a column that has only nulls in the first file.
            whole, z = theirs(q.replace(source, source[:-1] + ', union_by_name = true)'))
            if a == whole:
                more += 1
            else:
                bad += 1
                print('BAD', q.replace(folder.name, ''), '\n  ours  ', [v for v in a if v not in (whole or [])][:3], '\n  DuckDB', y or b[:3], '\n  with union_by_name', z or [v for v in whole if v not in a][:3], flush=True)
        elif not union and (a is None and re.search('type of nulls in the first file|NULL in the first file|where the table has a single value', x)) or a is None and 'no column s.a' in x:
            # DuckDB asks for every type to be equal, but not in a file that it has no need to open. A field of a struct that is null in all files is null there.
            other += 1
        else:
            bad += 1
            print('BAD', q.replace(folder.name, ''), '\n  ours  ', x or [v for v in a if b and v not in b][:3], '\n  DuckDB', y or [v for v in b if a and v not in a][:3], flush=True)
print(f'{seed}: {same} the same, {refused} refused by both, {more} right where DuckDB is not, {other} by one, {bad} bad')
if sim:
    sim.p.terminate()
sys.exit(bad > 0 or same < rounds)
