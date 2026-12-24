# json_paths.py BINARY SEED N: random queries that look several paths up in the same JSON, iceblood against DuckDB. One walk finds
# them all (pkg/exec/looks.blood), so this mixes chains of ->, conditions, CASE, TRY, repeated documents and malformed ones. Lists of
# paths and structs are read whole, by element or field, and through a subquery (pkg/engine/picked.blood).
import random, subprocess, sys, os, tempfile, duckdb, csv, io, json, collections
from concurrent.futures import ThreadPoolExecutor
csv.field_size_limit(10**9)
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
KEYS = ['a', 'b', 'c', 'a b', 'é', '0', '1', 'a"q', 'A']
LEAVES = ['0', '1', '-0', '-7', '2.50', '1e3', '1e400', '12345678901234567890', '"x"', '""', '"é"', '"\\u00e9"', '"a\\nb"', '"\\ud83d\\ude00"', '"1"', 'true', 'false', 'null', 'NaN']
def blank(): return R.choice(['', '', '', ' ', '\n\t'])
def key():
    k = R.choice(KEYS[:3]) if R.random() < .7 else R.choice(KEYS)
    return '"\\u%04x"' % ord(k) if len(k) == 1 and R.random() < .1 else json.dumps(k, ensure_ascii=R.random() < .5)
def value(d):
    r = R.random()
    if d == 0 or r < .3: return R.choice(LEAVES)
    n = R.choice([0, 1, 2, 3, 5])
    if r < .5: return '[' + blank() + (blank() + ',' + blank()).join(value(d - 1) for _ in range(n)) + blank() + (',' if n and R.random() < .1 else '') + ']'
    return '{' + blank() + (blank() + ',' + blank()).join(key() + blank() + ':' + blank() + value(d - 1) for _ in range(n)) + blank() + (',' if n and R.random() < .1 else '') + '}'
def broken():
    s = value(3)
    i = R.randrange(len(s) + 1)
    return s[:i] if R.random() < .4 else s[:i] + R.choice('{}[],:"\\x01-.') + s[i:]
con = duckdb.connect(config={'threads': 1})
work = tempfile.mkdtemp(prefix='iceblood-paths-')
ROWS = 6000
some = [value(3) for _ in range(40)]
rows = [(i, None if R.random() < .05 else value(4), None if R.random() < .05 else R.choice(some), broken() if R.random() < .01 else value(3), R.randrange(5)) for i in range(ROWS)]
import pyarrow as pa, pyarrow.parquet as pq
names = ['id', 'j', 'few', 'bad', 'n']
table = pa.table({n: [r[i] for r in rows] for i, n in enumerate(names)})
FILE = os.path.join(work, 't.parquet')
pq.write_table(table, FILE, row_group_size=2500, use_dictionary=['few'])
STEPS = ['a', 'b', 'c', '$.a', '$.b', '$.a.b', '$.a.a', '$.b.c', '$[0]', '$[1]', '$.a[0]', '$.a[1].b', '$.b[2]', '/a', '/a/0', '/b/a', '/0', '$', '', '$[-1]', '$.a[#-1]', '$."a b"', '$.é', 'é', '$.0', '$.a."0"', '/a/1', '$.*', '$.a[*]', 'A', '0']
def quoted(s): return "'" + s.replace("'", "''") + "'"
def one(j):
    x = j if R.random() < .85 else f'{j}::json'
    for _ in range(R.choice([0, 0, 0, 1, 1, 2])): x += '->' + (quoted(R.choice(STEPS[:27])) if R.random() < .85 else R.choice(['0', '1', '-1']))
    p = quoted(R.choice(STEPS))
    r = R.random()
    if r < .55: return f'({x}->>{p})'
    if r < .7: return f'({x}->{p})'
    return R.choice([f'json_type({x},{p})', f'json_exists({x},{p})', f'json_array_length({x},{p})', f'json_keys({x},{p})', f'json_value({x},{p})', f"json_extract_string({x},['a','$.b.a','/a/0'])", f"json_extract({x},['$.a','$[0]'])"])
PLAIN = [p for p in STEPS if '*' not in p]
def paths():
    return '[' + ', '.join(quoted(R.choice(PLAIN)) for _ in range(R.randrange(1, 5))) + ']'
def shape(d):
    names = R.sample(['a', 'b', 'c', 'A', 'a b', '0', 'zz'], R.randrange(1, 4))
    if 'A' in names and 'a' in names: names.remove('A')
    return {n: shape(d - 1) if d and R.random() < .3 else [R.choice(TYPES)] if R.random() < .15 else R.choice(TYPES) for n in names}
TYPES = ['VARCHAR', 'VARCHAR', 'BIGINT', 'DOUBLE', 'BOOLEAN', 'JSON']
def made(j):
    # A list or a struct, and one of its elements or fields.
    if R.random() < .5: return f"{R.choice(['json_extract_string', 'json_extract', 'json_value', 'json_type', 'json_exists'])}({j}, {paths()})", f'[{R.choice([1, 2, 3, 4, 5, -1, -2, 0])}]'
    t = shape(2)
    return f"{R.choice(['json_transform', 'from_json', 'from_json', 'from_json_strict'] if j != 'bad' and R.random() < .1 else ['json_transform', 'from_json'])}({j}, {quoted(json.dumps(t))})", f'."{R.choice(list(t))}"'
def item(j):
    r = R.random()
    if r < .1: return made(j)[0]
    if r < .2:
        x, k = made(j)
        return f'({x}){k}'
    # Not to BOOLEAN: DuckDB's cast refuses "1" and "y", which its json_transform takes.
    if r < .25: return f"try_cast({j}->{quoted(R.choice(PLAIN))} as {R.choice(['VARCHAR', 'BIGINT', 'DOUBLE'])})"
    if r < .75: return one(j)
    if r < .85: return f'case when n = {R.randrange(5)} then {one(j)}::varchar else {one(j)}::varchar end'
    if r < .93: return f'try({one(j)})'
    return f'case when json_valid({j}) then {one(j)}::varchar end'
def query():
    j = R.choice(['j', 'j', 'j', 'few', 'few', 'bad'])
    items = [item(j) for _ in range(R.randrange(2, 8))]
    where = []
    if R.random() < .5: where.append(f"id between {R.randrange(ROWS)} and {R.randrange(ROWS)}" if j != 'bad' else f'id between {(a := R.randrange(ROWS))} and {a + R.randrange(1, 60)}')
    if R.random() < .4: where.append(R.choice([f'{one(j)} is not null', f"({j}->>'a') = '1'", f"({j}->>'a') = '1' or ({j}->>'b') = 'x'", 'n > 2']))
    # First, since conditions run in the order in which they are written here.
    if j == 'bad' and R.random() < .6: where.insert(0, 'json_valid(bad)' if R.random() < .3 else f'id between {(a := R.randrange(ROWS))} and {a + 40}')
    cond = ' where ' + ' and '.join(where) if where else ''
    cols = ', '.join(f'{x} as x{i}' for i, x in enumerate(items))
    if R.random() < .25:
        # Elements and fields read above the list or struct, some below a filter on one of them.
        lists = [made(j) for _ in range(R.randrange(1, 3))]
        reads = [f'(l{i}){k}' if R.random() < .85 else f'l{i}' for i, (x, k) in enumerate(lists)] + [f'(l0){lists[0][1]}']
        inner = f"select id, {', '.join(f'{x} as l{i}' for i, (x, _) in enumerate(lists))} from T{cond}"
        said = ' || '.join(f"coalesce(hex(({x})::varchar), '-') || '|'" for x in reads)
        kept = R.choice(['', '', f' where {reads[-1]} is not null'])
        if R.random() < .4: return f'with w as ({inner}) select id, {said} s from w{kept} order by id'
        return f'select id, {said} s from (select * from ({inner}) q{kept}) order by id'
    shown = ' || '.join(f"coalesce(hex(x{i}::varchar), '-') || '|'" for i in range(len(items)))
    if R.random() < .25: return f'select x0::varchar g, count(*) c, count(x1) d, max(x{len(items) - 1}::varchar) m from (select {cols} from T{cond}) group by 1 order by 1 nulls last'
    return f'select id, {shown} s from (select id, {cols} from T{cond}) order by id'
def ours(q):
    p = subprocess.run([B, '--no-init', '--workers', '2', q.replace('from T', f"from '{FILE}'")], capture_output=True, timeout=60)
    if p.returncode or not p.stdout: return 'ERR ' + p.stderr.decode()[:300]
    return list(csv.reader(io.StringIO(p.stdout.decode(), newline='')))[1:]
con.execute(f"create view T as from '{FILE}'")
def duck(q):
    try: return [['NULL' if v is None else str(v) for v in r] for r in con.execute(q).fetchall()]
    except Exception as e: return 'ERR ' + str(e)[:300]
queries = [query() for _ in range(N)]
count = collections.Counter()
with ThreadPoolExecutor(2) as pool:
    for q, o in zip(queries, pool.map(ours, queries)):
        d = duck(q)
        if isinstance(o, str) and isinstance(d, str): count['both fail'] += 1
        # Which rows a condition drops before the next one looks at them differs, so ours may not meet the malformed one.
        elif isinstance(d, str) and 'Malformed' in d and ' where ' in q: count['only DuckDB met a malformed one'] += 1
        elif isinstance(o, str) or isinstance(d, str) or o != d:
            if isinstance(o, str) or isinstance(d, str): count['one fails'] += 1
            else: count['differ'] += 1
            if count['differ'] + count['one fails'] <= 6:
                print('BAD', q)
                if isinstance(o, str) or isinstance(d, str): print('  ours', o if isinstance(o, str) else 'ok', '\n  duck', d if isinstance(d, str) else 'ok')
                else:
                    i = next((i for i in range(min(len(o), len(d))) if o[i] != d[i]), None)
                    print('  rows', len(o), len(d), '' if i is None else f'\n  ours {o[i]}\n  duck {d[i]}\n  {rows[int(o[i][0])] if o[i][0].isdigit() and "group by" not in q else ""}')
        else: count['same'] += 1
print('seed', SEED, dict(count))
sys.exit(1 if count['differ'] or count['one fails'] else 0)
