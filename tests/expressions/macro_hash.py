# macro_hash.py BINARY SEED N: random HUGEINT arithmetic, characters by their number and lambdas that macros repeat, iceblood against
# DuckDB. Integers come from three files: small ones, any, and ones with nulls. A query that DuckDB refuses must fail here too.
# macro_hash.py BINARY: nanoseconds a row, with one worker and with four, of XXHash64 written as SQL macros, whole and in parts. The
# macros follow https://github.com/Cyan4973/xxHash/blob/dev/doc/xxhash_spec.md, whose hash DuckDB's answers were checked against.
import subprocess, sys, os, re, tempfile, time, random, duckdb
BIN = sys.argv[1]
MACROS = """create macro wrap64(x) as (x & 18446744073709551615::hugeint);
create macro times64(a, b) as wrap64(((a & 4294967295::hugeint) * b) + ((((a >> 32) * (b & 4294967295::hugeint)) & 4294967295::hugeint) << 32));
create macro plus64(a, b) as wrap64(a + b);
create macro rotl64(x, r) as wrap64(((x & ((1::hugeint << (64 - r)) - 1)) << r) | (x >> (64 - r)));
create macro p1() as 11400714785074694791::hugeint;
create macro p2() as 14029467366897019727::hugeint;
create macro p3() as 1609587929392839161::hugeint;
create macro p4() as 9650029242287828579::hugeint;
create macro p5() as 2870177450012600261::hugeint;
create macro byte_at(s, i) as ord(s[i + 1])::hugeint;
create macro lane(s, pos, n) as list_reduce(list_transform(range(n), lambda k: byte_at(s, pos + k) << ((8 * k)::integer)), lambda x, y: x + y);
create macro round64(acc, v) as times64(rotl64(plus64(acc, times64(v, p2())), 31), p1());
create macro merge64(acc, v) as plus64(times64(xor(acc, round64(0::hugeint, v)), p1()), p4());
create macro stripe_lane(s, seed, k) as list_reduce(list_prepend(seed, list_transform(range(length(s) // 32), lambda i: lane(s, i * 32 + k * 8, 8))), lambda acc, v: round64(acc, v));
create macro start64(n, v1, v2, v3, v4) as case when n < 32 then p5() else merge64(merge64(merge64(merge64(
  wrap64(rotl64(v1, 1) + rotl64(v2, 7) + rotl64(v3, 12) + rotl64(v4, 18)), v1), v2), v3), v4) end;
create macro tail8(h, s) as list_reduce(list_prepend(h, list_transform(range((length(s) % 32) // 8), lambda i: lane(s, length(s) - length(s) % 32 + i * 8, 8))), lambda acc, v: plus64(times64(rotl64(xor(acc, round64(0::hugeint, v)), 27), p1()), p4()));
create macro tail4(h, s) as case when length(s) % 8 >= 4 then plus64(times64(rotl64(xor(h, times64(lane(s, length(s) - length(s) % 8, 4), p1())), 23), p2()), p3()) else h end;
create macro tail1(h, s) as list_reduce(list_prepend(h, list_transform(range(length(s) % 4), lambda i: byte_at(s, length(s) - length(s) % 4 + i))), lambda acc, b: times64(rotl64(xor(acc, times64(b, p5())), 11), p1()));
create macro mix64(h, r, p) as times64(xor(h, h >> r), p);
"""
WHOLE = """with a as (select s, stripe_lane(s, wrap64(p1() + p2()), 0) v1, stripe_lane(s, p2(), 1) v2, stripe_lane(s, 0::hugeint, 2) v3, stripe_lane(s, 18446744073709551616::hugeint - p1(), 3) v4 from {table}),
  b as (select s, start64(length(s), v1, v2, v3, v4) h from a), c as (select s, tail8(plus64(h, length(s)), s) h from b),
  d as (select s, tail4(h, s) h from c), e as (select s, tail1(h, s) h from d), f as (select s, mix64(h, 33, p2()) h from e), g as (select s, mix64(h, 29, p3()) h from f)
  select s, xor(h, h >> 32) h from g"""
home = os.path.join(tempfile.gettempdir(), 'iceblood-macro-hash')
os.makedirs(home, exist_ok=True)
db = duckdb.connect()
db.execute(MACROS)


def speed(rows=200000):
    path = f'{home}/keys{rows}.parquet'
    keys = f"read_parquet('{path}')"
    # Keys of a web shop, of 8 to 48 characters.
    db.execute(f"""copy (select case i % 4 when 0 then 'order-' || (i + 10)::varchar when 1 then 'cart/' || substr(md5(i::varchar), 1, 11 + i % 9)
        when 2 then md5(i::varchar) else 'customer-' || lpad(i::varchar, 21, '0') || '@shop.example/visit' end s from range({rows}) t(i)) to '{path}' (row_group_size 20480)""")
    x = 'length(s) * 1234567890123::hugeint'
    parts = {
        'whole': f"select sum(h % 1000003), count(*) from ({WHOLE.replace('{table}', keys)})",
        'eight bytes': f'select sum(lane(s, 0, 8) % 1000003) from {keys}',
        'round': f'select sum(times64(rotl64(plus64(length(s), times64({x}, p2())), 31), p1()) % 1000003) from {keys}',
        'mix': f'select sum(xor(mix64(mix64({x}, 33, p2()), 29, p3()), 1::hugeint) % 1000003) from {keys}',
        'characters': f'select sum(ord(s[1]) * 3 + ord(s[2]) * 5 + ord(s[3]) * 7 + ord(s[4])) from {keys}',
    }
    for name, q in parts.items():
        out = []
        for workers in (1, 4):
            db.execute(f'set threads = {workers}')
            best = []
            for _ in range(3):
                start = time.time()
                want = db.execute(q).fetchall()
                best.append(time.time() - start)
            p = subprocess.run([BIN, '--no-init', '--workers', str(workers), '--repeat', '3', MACROS + q], capture_output=True, text=True)
            answers = [l for l in p.stdout.split('\n') if re.match(r'^[\d.,]+$', l)]
            if p.returncode or [float(v) for v in answers[-1].split(',')] != [float(v) for v in want[0]]: sys.exit(f'{name}: {p.stderr or answers[-1]}, not {want}')
            ours = min(int(t) for t in re.findall(r'time_us=(\d+)', p.stdout + p.stderr))
            out.append(f'{workers} workers: iceblood {ours * 1000 / rows:.0f}, DuckDB {min(best) * 1e9 / rows:.0f}')
        print(f'{name}: ' + '; '.join(out), flush=True)


if len(sys.argv) == 2: sys.exit(speed())
SEED, N = int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
pick = R.choice
for f in range(3):
    big = '% 1000' if f == 0 else ''
    null = lambda k: f'case when i % {k} = 0 then null else ' if f == 2 else 'case when false then null else '
    db.execute(f"""copy (select i, {null(5)} (hash(i) {big} // 2)::bigint * case when i % 3 = 0 and {f} > 0 then -1 else 1 end end a, {null(7)} (hash(i + 5) {big} // 2)::bigint end b,
        (hash(i + 9) % 100)::integer - {0 if f == 0 else 9} n, {null(4)} case i % 6 when 0 then '' when 1 then 'é' || i || 'ü€' when 2 then repeat('añ', (i % 40)::int) else md5(i::varchar) || repeat('x', (i % 50)::int) end end s
        from range(5000) t(i)) to '{home}/{f}.parquet'""")
LARGE = ['18446744073709551615', '18446744073709551616', '-1', '0', '1', '170141183460469231731687303715884105727', '-9223372036854775809', '4294967295']


def number(depth):
    """A HUGEINT."""
    if depth == 0 or R.random() < 0.1: return pick(['a::hugeint', 'b::hugeint', 'n::hugeint', f'{pick(LARGE)}::hugeint', f'ord(s[n])::hugeint', f'(a::hugeint * b)'])
    x, y, kind = number(depth - 1), number(depth - 1), R.randrange(12)
    if kind < 3: return f'({x} {pick("&|")} {y})'
    if kind == 3: return f'xor({x}, {y})'
    if kind == 4: return f'({x} {pick("+-")} {y})'
    if kind == 5: return f'(({x} & {pick(["4294967295", "1048575"])}::hugeint) * ({y} >> {R.randrange(40, 127)}))'
    if kind == 6: return f'({x} >> {pick([str(R.randrange(128)), "abs(n)", "64", "0"])})'
    if kind == 7: return f'(({x} & {pick(["4294967295", "18446744073709551615"])}::hugeint) << {R.randrange(1, 60)})'
    if kind == 8: return f'({x} {pick(["%", "//"])} {pick([str(1 << R.randrange(120)), "3", "-8", "18446744073709551616", "0"])}::hugeint)'
    if kind == 9: return f'(~({x}))'
    if kind == 10: return pick([f'times64({x} & 18446744073709551615::hugeint, {y} & 18446744073709551615::hugeint)', f'rotl64({x} & 18446744073709551615::hugeint, {R.randrange(1, 64)})', f'xor({x}, {x} >> {R.randrange(1, 100)})'])
    return repeated(depth - 1)


def character():
    at = pick(['n', '1', '2', '-1', '0', '-3', 'n // 7', '40', 'n - 60'])
    return pick([f's[{at}]', f's[{at}:{at}]', f'substr(s, {at}, 1)', f'substr(s, 3, 1)', f's[{at}:{pick(["n", "3"])}]', f'substr(s, {at}, {pick(["2", "0", "n"])})'])


def repeated(depth):
    """A lambda that a macro has more than once, and one that differs from it in one place."""
    ends = pick(['3', 'abs(n) % 5', 'length(s) % 4'])
    body = pick([f'ord(s[k + 1])::hugeint << (8 * k)::integer', 'k * n::hugeint', f'xor({number(0)}, k::hugeint)', 'list_sum(list_transform(range(k + 1), lambda j: j * k + n))::hugeint'])
    where = pick(['', '', ' if k <> 1'])
    l = f'list_transform(range({ends}), lambda k: {body})' if not where else f'[{body} for k in range({ends}){where}]'
    start = number(min(depth, 1))
    fold = f'list_reduce(list_prepend({start}, {l}), lambda y, x: {pick(["x + (y & 65535::hugeint)", "xor(x, y)", "x & y"])})'
    return pick([f'mix64({fold} & 18446744073709551615::hugeint, {R.randrange(1, 60)}, p3())', f'xor({fold}, {fold} >> 3)', f'xor({fold}, {fold.replace("range(3)", "range(4)")})', f'(len({l}) + len({l}))::hugeint'])


def query():
    t = f"'{home}/{R.randrange(3)}.parquet'"
    x = pick([lambda: number(3), lambda: number(4), lambda: repeated(2), lambda: f'{pick(["ord", "ascii", "unicode"])}({character()})'])()
    return pick([f'select i, ({x})::varchar x from {t}', f'select i, ({x})::varchar x from {t}', f'select i, ({x})::varchar x from {t} where n > 40 and ({x}) is not null',
        f'select count(*), min({x})::varchar, max({x})::varchar from {t}', f'select i from {t} where ({x}) > 7', f'select i, case when n % 2 = 0 then ({x})::varchar else (n + 1)::varchar end x from {t}'])


ok = bad = failed = 0
out = f'{home}/out.parquet'
for _ in range(N):
    q = query()
    try: want = db.execute(q).fetchall()
    except duckdb.Error as e: want = str(e)
    p = subprocess.run([BIN, '--no-init', f"{MACROS} copy ({q}) to '{out}'"], capture_output=True, text=True)
    got = db.execute(f"from '{out}'").fetchall() if p.returncode == 0 else p.stderr
    if type(want) == str and type(got) == str: failed += 1
    elif type(want) != str and type(got) != str and sorted(map(repr, got)) == sorted(map(repr, want)): ok += 1
    else:
        bad += 1
        print('BAD', q, '\n    ', [x[:300] if type(x) == str else 'an answer' for x in (want, got)])
print(f'seed {SEED}: {ok} ok, {failed} refused by both, {bad} bad')
