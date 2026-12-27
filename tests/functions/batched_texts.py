"""batched_texts.py BINARY [SEED] [N]: functions that make text, a batch at a time, compared with DuckDB row by row.

The strings and numbers are nearly all different, so that no dictionary or cache of recent values answers. They have Unicode, bytes at
every edge, nulls, numbers at the ends of their types and values that a function refuses, which TRY makes null. Each call is read
as it is, filtered, as a grouping key and inside another call, since what reads a text decides how it is stored."""
import csv, io, json, os, random, subprocess, sys, tempfile
import duckdb

BINARY, SEED, N = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 150
R = random.Random(SEED)
ROWS = 30_000
con = duckdb.connect()
con.execute("set threads=2; set timezone='UTC'")
folder = tempfile.mkdtemp(prefix='iceblood-batched-')
FILE = os.path.join(folder, 't.parquet')

ALPHABET = 'abcXYZ019 -_/.%\\+=,éßñ中文😀\u0301"\''
def text(i):
    if R.random() < 0.05: return None
    if R.random() < 0.02: return ''
    plain = R.random() < 0.7
    return ''.join(R.choice(ALPHABET[:18] if plain else ALPHABET) for _ in range(R.choice([1, 3, 7, 8, 9, 15, 16, 17, 31, 40]))) + str(i)
def number(low, high):
    if R.random() < 0.05: return None
    if R.random() < 0.1: return R.choice([0, 1, -1, 9, 10, 99, 100, 999, 1000, 1023, 1024, low, high, low + 1, high - 1])
    return R.randrange(low, high + 1) >> R.randrange(0, 60) if high > 2 ** 40 else R.randrange(low, high + 1)
def rows():
    out = io.StringIO()
    w = csv.writer(out)
    for i in range(ROWS):
        row = [i, text(i), number(-2 ** 63, 2 ** 63 - 1), number(1 - 2 ** 31, 2 ** 31 - 1), number(0, 0x110010), number(0, 86399999999),
            number(-5000, 5000), number(-2000, 2000), number(-400000000000000, 400000000000000)]
        w.writerow(['\\N' if v is None else v for v in row])
    return out.getvalue()
source = os.path.join(folder, 't.csv')
with open(source, 'w', newline='') as f: f.write(rows())
con.execute(f"""copy (select i, s, b, n, c, (time '00:00:00' + to_microseconds(t)) t,
 m, d, u, n % 2 = 0 o, encode(s) e, upper(hex(s)) h, to_base64(encode(s)) h64
 from read_csv('{source}', header=false, nullstr='\\N', auto_detect=false, delim=',', quote='"', escape='"',
 columns={{'i':'INT','s':'VARCHAR','b':'BIGINT','n':'INT','c':'INT','t':'BIGINT','m':'INT','d':'INT','u':'BIGINT'}}))
 to '{FILE}' (format parquet)""")

def quoted(): return "'" + ''.join(R.choice(ALPHABET) for _ in range(R.choice([1, 1, 2, 4]))).replace("'", "''") + "'"
CALLS = [
    lambda: f"to_hex({R.choice('bn')})", lambda: f"to_binary({R.choice('bn')})", lambda: "hex(s)", lambda: "hex(e)", lambda: "to_binary(s)",
    lambda: "to_base64(e)", lambda: f"to_base64(try(({R.choice(['s', 'left(s, 5)'])})::blob))", lambda: "hex(try(unhex(h)))", lambda: "hex(try(unhex(s)))", lambda: "hex(try(from_base64(h64)))",
    lambda: "try(chr(c))", lambda: "chr(abs(n) % 50000 + 1)", lambda: f"to_base(abs(n), {R.randrange(2, 37)})", lambda: f"to_base(abs(n), {R.randrange(2, 37)}, {R.randrange(0, 65)})",
    lambda: "format_bytes(b)", lambda: "formatReadableDecimalSize(b)", lambda: "strip_accents(s)", lambda: "reverse(s)",
    lambda: f"translate(s, {quoted()}, {quoted()})", lambda: f"trim(s, {quoted()})", lambda: f"ltrim(s, {quoted()})", lambda: f"rtrim(s, {quoted()})",
    lambda: f"left(s, {R.randrange(-12, 13)})", lambda: f"right(s, {R.randrange(-12, 13)})", lambda: f"split_part(s, {quoted()}, {R.randrange(-3, 4) or 1})",
    lambda: f"string_split(s, {quoted()})[{R.randrange(1, 4)}]", lambda: f"lpad(s, {R.randrange(0, 30)}, {quoted()})", lambda: f"rpad(s, {R.randrange(0, 30)}, {quoted()})",
    lambda: f"repeat(s, {R.randrange(-1, 5)})", lambda: f"repeat({quoted()}, abs(n) % 9)", lambda: f"left({quoted()}, n % 5)", lambda: "url_encode(s)", lambda: "parse_filename(s)", lambda: "parse_dirname(s)",
    lambda: "t::varchar", lambda: "(to_months(m) + to_days(d) + to_microseconds(u))::varchar", lambda: "to_microseconds(u)::varchar", lambda: "o::varchar", lambda: "epoch_us(timestamp '2020-01-01' + to_microseconds(u))::varchar",
    lambda: f"ends_with(s, {quoted()})::varchar", lambda: f"ends_with(s, '{R.randrange(100)}')::varchar", lambda: f"to_hex(i // {R.choice([1, 50, 7000])})",
]
SHAPES = [
    lambda e: f"select i, {e} x from T order by i",
    lambda e: f"select i, {e} x from T where {R.choice(['n > 0', 'i % 3 = 0', 's is not null', 'b < 0 or o'])} order by i",
    lambda e: f"select {e} x, count(*), min(i) from T group by 1 order by 3",
    lambda e: f"select count(distinct {e}), min({e}), max({e}), count({e}), sum(length({e})) from T",
    lambda e: f"select i, upper({e}) || '|' || coalesce({e}, 'none') x from T order by i",
    lambda e: f"select i, {e} x from T order by {e} nulls last, i limit 50",
]
def shown(v): return '\x00' if v is None else str(v)

bad, refused = 0, []
for k in range(N):
    q = R.choice(SHAPES)(CALLS[k % len(CALLS)]())
    try: want = [[shown(v) for v in r] for r in con.execute(q.replace('from T', f"from '{FILE}'")).fetchall()]
    except duckdb.Error as x: want = 'error ' + str(x).split('\n')[0]
    p = subprocess.run([BINARY, '--no-init', '--workers', R.choice(['1', '4']), '--mode', 'json', q.replace('from T', f"from '{FILE}'")], capture_output=True)
    if p.returncode: got = 'error ' + p.stderr.decode(errors='replace')[:200]
    else:
        got = [[shown(v) for v in r.values()] for r in map(json.loads, p.stdout.decode().splitlines())] if p.stdout[:1] == b'{' else [[shown(v) for v in r.values()] for r in json.loads(p.stdout or b'[]')]
    if isinstance(want, str) and isinstance(got, str):
        refused.append(q)
        continue
    if want == got: continue
    bad += 1
    odd = next(((a, b) for a, b in zip(want, got) if a != b), (len(want), len(got))) if not isinstance(want, str) and not isinstance(got, str) else (want[:200], got[:200])
    print(f'{q}\n  DuckDB {str(odd[0])[:300]}\n  ours   {str(odd[1])[:300]}')
print(f'{N} queries, {bad} bad, {len(refused)} refused by both, seed {SEED}')
if len(refused) > N // 20: print('refused:', *refused[:5], sep='\n  ')
sys.exit(bad > 0)
