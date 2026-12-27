# list_folds.py BIN SEED N: list_avg, list_product, list_sum and list_position over lists in Parquet files and over lists that a query makes, lengths
# of numbers as text, shifts, and centuries, against DuckDB. Lists are null, empty or hold nulls, and numbers go to the ends of their types.
import csv, io, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); db = duckdb.connect(); D = tempfile.TemporaryDirectory(); T = f"'{D.name}/t.parquet'"
NUMBERS = {'t': 'TINYINT', 'i': 'INTEGER', 'b': 'BIGINT', 'u': 'UINTEGER', 'p': 'DECIMAL(9, 2)', 'q': 'DECIMAL(18, 6)', 'h': 'HUGEINT', 'f': 'REAL', 'd': 'DOUBLE'}
ENDS = {'t': (-128, 127), 'i': (-2**31, 2**31 - 1), 'b': (-2**63, 2**63 - 1), 'u': (0, 2**32 - 1), 'p': ('-9999999.99', '9999999.99'), 'q': ('-999999999999.999999', '0.000001'), 'h': (-2**127, 2**127 - 1), 'f': (-0.5, 1e10), 'd': (1e-300, 2.5)}


def value(c, rare=.03):
    x = R.random()
    if x < .12: return 'NULL'
    if x < .12 + rare: return str(R.choice(ENDS[c]))
    return str(R.choice([0, 1, 2, 3, 9, 10, 11, 99, 100, 101] + [R.randrange(1000)] + ([] if c == 'u' else [-1, -3, -10, -100]))) if c != 't' else str(R.randrange(-12, 101))


def items(c):
    x = R.random()
    return 'NULL' if x < .1 else f"[{', '.join(value(c, .01) for _ in range(R.choice([0, 1, 2, 3, 5, 20])))}]"


rows = [f"({i}, {', '.join(value(c) for c in NUMBERS)}, {', '.join(items(c) for c in NUMBERS)}, DATE '{R.choice(['0001-01-01', '0099-12-31', '0100-01-01', '1900-12-31', '1901-01-01', '2000-06-01', '2001-01-01', '1000-12-31'])}' + {R.randrange(-3, 400)})" for i in range(3000)]
db.execute(f"create table t (id INTEGER, {', '.join(f'{c} {k}' for c, k in NUMBERS.items())}, {', '.join(f'l{c} {k}[]' for c, k in NUMBERS.items())}, day DATE)")
for k in range(0, len(rows), 500): db.execute(f"insert into t values {', '.join(rows[k:k + 500])}")
db.execute(f"copy t to {T} (row_group_size 2048)")


def call():
    c = R.choice(list(NUMBERS)); whole = R.choice('tibu'); l = R.choice([f'l{c}', f'l{c}', f'list_filter(l{c}, lambda x: x > 1)', f'[{c}, {c}]', f'l{c}[2:]'])
    match R.randrange(9):
        case 0: return f'list_avg({l})'
        case 1: return f'list_product({l})'
        case 2: return f'list_sum({l})'
        case 3 | 4: return f"list_position({l}, {R.choice([value(c), value(c), c, '3', '100'])})"
        case 5: return f"{R.choice(['length', 'strlen'])}({R.choice('tibupqh')}::varchar)"
        case 6: return f"{whole} >> {R.choice(['0', '1', '7', '31', '63', '64', '-1', 't', 'i % 70', 'NULL'])}"
        case 7: return f"abs({whole} // 2)::{R.choice(['BIGINT', 'HUGEINT'])} << {R.choice(['0', '1', '3', '30', 'abs(t % 20)'])}"
        case _: return f"{R.choice(['century', 'decade', 'millennium'])}(day{R.choice(['', '::timestamp'])})"


def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-12 * max(abs(float(x)), abs(float(y)))
    except ValueError: return False


bad = refused = 0
for _ in range(N):
    q = f"select id, {call()} from {T} where id {R.choice(['>= 0', '< 2000', '% 3 = 1'])} order by id"
    if R.random() < .3: q = f"select id % 7, max(v), count(v) from ({q.replace(', ', ' id, ', 1).replace('select id id', 'select id').replace(f' from {T}', f' v from {T}')}) group by 1 order by 1"
    try: want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
    except duckdb.Error: want = None
    p = subprocess.run([BIN, '--no-init', '--mode', 'csv', q], capture_output=True, text=True)
    got = None if p.returncode else list(csv.reader(io.StringIO(p.stdout)))[1:]
    if want is None or got is None:
        refused += want is None and got is None
        if (want is None) != (got is None): bad += 1; print('REFUSED BY', 'DuckDB' if want is None else 'iceblood', q, p.stderr[-150:])
        continue
    wrong = [(x, y) for x, y in zip(got, want) if not all(map(same, x, y))]
    if wrong or len(got) != len(want): bad += 1; print('DIFFERS', q, wrong[:3])
print(f'{N} queries, {bad} differ, {refused} that both refuse')
sys.exit(bad > 0)
