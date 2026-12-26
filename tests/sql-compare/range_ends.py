# range_ends.py BIN SEED N: RANGE frames with offsets around the smallest and largest key of a type, infinite dates and timestamps among them. The right
# counts are worked out here with Python's integers. DuckDB fails with an overflow where a frame ends outside the type.
import csv, io, os, random, subprocess, sys

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
LOW, HIGH = -2**63, 2**63 - 1
INF = float('inf')
DAY = 86_400_000_000
bad = 0
for k in range(N):
    kind = C(['bigint', 'bigint', 'timestamp', 'date'])
    if kind == 'bigint':
        keys = [C([LOW, LOW + 1, LOW + 2, LOW + 5, -3, 0, 2, 7, HIGH - 5, HIGH - 2, HIGH - 1, HIGH]) for _ in range(R.randrange(1, 9))]
        step = lambda: C([0, 1, 2, 3, 6, HIGH, HIGH - 1, 2**62])
        text, offset = lambda x: f'({x})::bigint' if x != LOW else '(-9223372036854775807 - 1)', str
    elif kind == 'timestamp':
        keys = [C([-INF, INF, HIGH - 1 - R.randrange(3) * DAY, HIGH - 1 - 5 * 10**6, 0, DAY]) for _ in range(R.randrange(1, 9))]
        step = lambda: C([0, 1, 5 * 10**6, DAY, 3 * DAY])
        text = lambda x: "'infinity'::timestamp" if x == INF else "'-infinity'::timestamp" if x == -INF else f'make_timestamp({x})'
        offset = lambda n: f'to_microseconds({n})'
    else:
        keys = [C([-INF, INF, 0, 1, 5, -4]) for _ in range(R.randrange(1, 9))]
        step = lambda: C([0, 1, 3, 9])
        text = lambda x: "'infinity'::date" if x == INF else "'-infinity'::date" if x == -INF else f"(date '1970-01-01' + ({x}))"
        offset = lambda n: f"interval '{n} days'"
    down, own = R.random() < .5, R.random() < .3
    sign = lambda: C([-1, 1])
    a, b = sorted([(sign() * step()), (sign() * step())])
    part = lambda n: f'{offset(abs(n)) if not own else offset(abs(n)) + " + (i - i)" if kind == "bigint" else offset(abs(n))} {"preceding" if n < 0 else "following"}'
    rows = ', '.join(f'({i}, {text(x)})' for i, x in enumerate(keys))
    q = f"select i, count(*) over (order by x {'desc' if down else ''} range between {part(a)} and {part(b)}) from (values {rows}) t(i, x) order by i"
    way = -1 if down else 1
    want = [str(sum(a <= (y - x) * way <= b if INF not in (abs(x), abs(y)) else x == y for y in keys)) for x in keys]
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    got = [r[1] for r in csv.reader(io.StringIO(p.stdout)) if r and r[0].isdigit()]
    if got != want: bad += 1; print('BAD', q, 'want', want, 'got', got, p.stderr[-300:], flush=True)
print(f'{SEED}: {N} queries, {bad} bad')
sys.exit(bad > 0)
