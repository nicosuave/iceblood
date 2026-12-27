"""One table in Iceberg's REST catalog and its twin in DuckDB, read by every engine and checked against the specification. For the other scripts here."""
import decimal, os, sys, re, time, logging, subprocess, threading, warnings, traceback
from collections import Counter
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'spark'))
from lab import Lab
from pyiceberg.catalog.rest import RestCatalog
import history, spec
from data import LAYOUTS, SORTED, rows, text, filters, orders
from trino import Trino
warnings.filterwarnings('ignore'); logging.disable(logging.WARNING)

TALLY = Counter(); CANT = Counter(); CHECKS = Counter(); BAD = []
SPARK_TYPES = {'varchar': 'string', 'timestamp': 'timestamp_ntz', 'timestamptz': 'timestamp', 'blob': 'binary', 'int[]': 'array<int>', 'map(varchar, bigint)': 'map<string, bigint>',
               'struct(u bigint, v varchar)[]': 'array<struct<u: bigint, v: string>>', 'struct(a int, b varchar, c struct(d double))': 'struct<a: int, b: string, c: struct<d: double>>'}

TRINO_TYPES = {'float': 'real', 'timestamp': 'timestamp(6)', 'timestamptz': 'timestamp(6) with time zone', 'blob': 'varbinary', 'int[]': 'array(integer)', 'struct(a int, b varchar, c struct(d double))': 'row(a integer, b varchar, c row(d double))', 'struct(u bigint, v varchar)[]': 'array(row(u bigint, v varchar))', 'time': 'time(6)'}
# By column.
FLINK_TYPES = {'k': 'bigint', 'g': 'int', 'i': 'int', 's': 'string', 'b': 'boolean', 'n': 'bigint', 'r': 'float', 'f': 'double', 'd9': 'decimal(9,2)', 'd18': 'decimal(18,4)', 'd38': 'decimal(38,10)', 'day': 'date', 'ts': 'timestamp(6)', 'tz': 'timestamp_ltz(6)', 'x': 'bytes', 'st': 'row<a int, b string, c row<d double>>', 'l': 'array<int>', 'm': 'map<string, bigint>', 'ls': 'array<row<u bigint, v string>>'}

def in_parts(script, kinds, more=()):
    """The kinds of table to make here: those named in the arguments. Without any, runs `script` with the arguments `more` as up to four processes, adds up what they say and ends."""
    only = sys.argv[2:]
    if only: return [k for k in kinds if any(x in k for x in only)]
    # Each has a Spark, a Trino and a Flink, about 4 GB together.
    n = max(1, min(4, os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') // 5_000_000_000))
    parts = [subprocess.Popen([sys.executable, '-u', script, sys.argv[1], *more, *kinds[i::n]], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) for i in range(n)]
    total = Counter()
    def follow(p):
        for line in p.stdout:
            print(line, end='', flush=True)
            if m := re.match(r'TOTAL (.{10}) (.*)$', line): total.update({(m[1], k): int(n) for n, k in re.findall(r'(\d+) ([^,]+)', m[2])})
    threads = [threading.Thread(target=follow, args=(p,)) for p in parts]
    for t in threads: t.start()
    for t in threads: t.join()
    bad = max(abs(p.wait()) for p in parts)
    print('All together:')
    for who in dict.fromkeys(w for w, _ in total): print(' ', who, ', '.join(f'{n} {k}' for (w, k), n in total.items() if w == who))
    sys.exit(bad > 0)


def start():
    """The catalog, Spark, Trino and PyIceberg over it, and DuckDB."""
    global L, P, T, D
    L = Lab(sys.argv[1]); P = RestCatalog('l', uri=L.uri); T = Trino(L.uri); D = L.D; D.execute('load iceberg'); D.execute('load icu')
    return L, P, T, D


def make_by_spark(t, props):
    """The table `t` in the catalog, made by Spark with the properties `props`."""
    part = re.sub(r'\b(day|year|hour)\(', r'\1s(', t.part); props = {'format-version': t.v, **props}
    L.spark(f"create table d.{t.name} ({', '.join(f'{c} {SPARK_TYPES.get(y, y)}' for c, y in t.cols)}) using iceberg {f'partitioned by ({part})' if part else ''} tblproperties({', '.join(f"'{k}'='{v}'" for k, v in props.items())})")
    if t.order: L.spark(f'alter table d.{t.name} write ordered by {t.order}')


def end(began):
    print(f'\n{time.time() - began:.0f} s')
    for who in dict.fromkeys(w for w, _ in TALLY): print(f'TOTAL {who:10}', ', '.join(f'{TALLY[who, k]} {k}' for k in ('right', 'WRONG', 'REFUSED', "can't") if TALLY[who, k]))
    print(f'TOTAL checks     {sum(CHECKS.values())} made'); print(f'{len(CHECKS)} requirements of the specification')
    for (who, m), n in CANT.most_common(20): print(f'{n} x {who} can\'t: {m}')
    T.stop(); L.bad = len(BAD); L.end('')


def columns(name): return [(c, str(y)) for c, y, *_ in D.execute(f'describe {name}').fetchall()]


class Table:
    def __init__(s, name, layout, v):
        s.name = name; s.v = v; s.order = SORTED.get(layout); part, s.cols = LAYOUTS[layout]; s.cols = list(s.cols); s.spark = s.cols[-1][0] != 'u'; s.ids = {}; s.part = part; s.what = 'create'; s.alone = False; s.still = None; s.rows = {}; s.kind = None; s.seq = 0; s.now = [c for c, _ in s.cols]
        D.execute(f"create table {s.name} ({', '.join(f'{c} {t}' for c, t in s.cols)})")

    def do(s, what, ice, duck=None):
        """The same statement in both. `{t}` is the table."""
        s.what = what; s.still = (ice if isinstance(ice, str) else ice[0]).split()[0] in ('insert', 'delete', 'call', 'alter', 'truncate') or None
        for q in [ice] if isinstance(ice, str) else ice: L.ice(q.replace('{t}', 'd.' + s.name))
        for q in [duck or ice] if isinstance(duck or ice, str) else duck or ice:
            if q: D.execute(q.replace('{t}', s.name))
        s.check()

    def say(s, kind, who, text):
        TALLY[who, kind] += 1
        if kind in ('WRONG', 'REFUSED'): BAD.append((s.name, s.what, who, text)); print(f'{kind} {who}: {s.name} after {s.what}\n    {text}', flush=True)

    def text(s, rel):
        return sorted(D.execute(f'select {text(s.columns)} from {rel}').fetchall(), key=lambda r: [(x is None, x or '') for x in r])

    def compare(s, who, rel, want):
        try: got = s.text(rel)
        except Exception as e: s.cant(who, e); return
        if got == want: s.say('right', who, ''); return
        if who == 'PyIceberg' and s.v >= 3 and s.part == 'f' and all(r in got for r in want): TALLY[who, "can't"] += 1; CANT[who, 'deletion vectors in partition NaN: it compares the partition of file and vector, and NaN is not equal to itself'] += 1; return
        a = [r for r in want if r not in got]; b = [r for r in got if r not in want]; d = [(c, x, y) for c, x, y in zip(s.names, a[0], b[0]) if x != y] if a and b else a[:1] or b[:1]
        s.say('WRONG', who, f'{len(want)} rows expected, {len(got)} read, {len(a)} missing: {str(d)[:400]}')

    def check(s):
        """Everybody reads the table. With `alone`, only iceblood does unless it is wrong: then the others tell whose fault that is."""
        s.columns = columns(s.name); s.names = [c for c, _ in s.columns]
        n = len(BAD); want = s.text(s.name); t = P.load_table('d.' + s.name); meta = spec.local(t.metadata_location); s.meta = spec.metadata(meta); out = f'{L.W}/{s.name}.parquet'
        try: L.ice(f"copy (select * from d.{s.name}) to '{out}' (format parquet)"); s.compare('iceblood', f"'{out}'", want)
        except RuntimeError as e: s.say('REFUSED', 'iceblood', str(e))
        fs, q = filters(s.names); s.pruned(fs, q); s.ordered(); s.extremes()
        if s.alone and len(BAD) == n: s.spec(meta); return
        s.compare('DuckDB', f"iceberg_scan('{meta}')", want)
        try: a = t.scan().to_arrow()
        except Exception as e: a = None; s.cant('PyIceberg', e)
        if a is not None: D.register('py_rows', a); s.compare('PyIceberg', 'py_rows', want)
        try: a = T.arrow('d.' + s.name, D.execute(f'select * from {s.name} limit 0').to_arrow_table().schema)
        except Exception as e: a = None; s.cant('Trino', e)
        if a is not None: D.register('trino_rows', a); s.compare('Trino', 'trino_rows', want)
        if s.spark:
            try: a = L.S.table('d.' + s.name).toArrow()
            except Exception as e: a = None; s.cant('Spark', e)
            if a is not None: D.register('spark_rows', a); s.compare('Spark', 'spark_rows', want)
            # After an upgrade rows have no ids until the first commit.
            now = t.current_snapshot()
            tracked = s.v >= 3 and (now is None or any(x.get('first-row-id') is not None for x in s.meta['snapshots'] if x['snapshot-id'] == now.snapshot_id))
            if tracked: s.lineage()
            s.places(tracked)
        s.spec(meta)

    def spec(s, meta):
        try: made, wrong = spec.check(meta)
        except Exception as e: made = Counter(); wrong = [('the check itself failed', traceback.format_exc()[-600:])]
        try: more, broken = history.check(meta); made = made + more; wrong = wrong + broken
        except Exception as e: wrong = wrong + [('the check itself failed', traceback.format_exc()[-600:])]
        CHECKS.update(made); seen = Counter()
        for k, what in wrong:
            seen[k] += 1
            if seen[k] == 1: s.say('WRONG', 'spec', f'{k}: {what}')
        if not wrong: s.say('right', 'spec', '')

    def pruned(s, fs, q):
        """Whether filters find in the table what they find in DuckDB's own."""
        want = [tuple(None if x is None else str(x) for x in r) for r in D.execute(q.replace('{t}', s.name)).fetchall()]
        # In pieces: planning takes longer than in proportion to the number of scans in one statement.
        qs = q.split(' union all '); qs = [' union all '.join(qs[i:i + 60]) for i in range(0, len(qs), 60)]
        try: got = [tuple(None if x == 'NULL' else x for x in r) for one in qs for r in L.ice(one.replace('{t}', 'd.' + s.name))]
        except RuntimeError as e: s.say('REFUSED', 'filters', str(e)); return
        bad = [(fs[int(a[0])], a[1:], b[1:]) for a, b in zip(want, got) if a != b] if len(want) == len(got) else ['not as many answers']
        s.say('WRONG' if bad else 'right', 'filters', f'{len(bad)} of {len(fs)}: {bad[:3]}')

    def cant(s, who, e):
        m = re.sub(r'\s+', ' ', str(e).split('Caused by: ')[-1].split('LINE 1:')[0])[:160]
        if any(x in m for x in ('not yet supported', 'not yet support', 'Unsupported', 'not supported', 'Not implemented', "must have a non-negative 'sequence-number'")): m = re.sub(r'\d{6,}', '#', m); TALLY[who, "can't"] += 1; CANT[who, m] += 1
        # Trino writes the paths in position deletes so. Ours never are (`delete.path-encoding` in spec.py).
        elif who == 'PyIceberg' and 'DeltaLengthByteArrayDecoder' in m: TALLY[who, "can't"] += 1; CANT[who, m] += 1
        # Files with dates of a column that became one of timestamps, which the specification allows.
        elif (who, True) in (('Spark', 'TimeStampMicroVector cannot be cast' in m), ('PyIceberg', "no attribute 'tz'" in m)): TALLY[who, "can't"] += 1; CANT[who, 'dates in the files of a timestamp: ' + m[:60]] += 1
        else: s.say('REFUSED', who, f'{type(e).__name__} {m}')

    def ordered(s):
        """Whether ORDER BY gives the order that DuckDB finds in its own table."""
        qs = orders(s.names); want = [[str(x) for x, in D.execute(q.replace('{t}', s.name)).fetchall()] for q in qs]; got = {0: []}; now = got[0]
        try:
            for r in L.ice('; '.join(qs).replace('{t}', 'd.' + s.name)):
                if re.fullmatch(r'o\d+', r[0]): now = got.setdefault(int(r[0][1:]), [])
                else: now.append(r[0])
        except RuntimeError as e: s.say('REFUSED', 'order', str(e)); return
        bad = [(q, a[:9], got.get(i, [])[:9]) for i, (q, a) in enumerate(zip(qs, want)) if got.get(i, []) != a]
        s.say('WRONG' if bad else 'right', 'order', f'{len(bad)} of {len(qs)}: {bad[:2]}')

    def extremes(s):
        """Least and greatest values, which may come from the bounds in manifests, whoever wrote those."""
        cs = [c for c, y in s.columns if re.match(r'(TINY|SMALL|BIG)?INT|INTEGER|DATE|TIMESTAMP|DECIMAL|VARCHAR$', y) and not y.endswith(']')]
        qs = [f"select '{c}' c, min({c}) lo, max({c}) hi, count({c}) n from {{t}}{w}" for c in cs for w in ('', ' where k > 60')]
        def one(x):
            x = 'NULL' if x is None else format(x, 'f') if isinstance(x, decimal.Decimal) else str(x)
            return re.sub(r'\+00:00$', '+00', x) if '+' in x else x.rstrip('0').rstrip('.') if re.fullmatch(r'-?\d+\.\d+', x) else x
        text = lambda r: tuple(map(one, r))
        want = [text(D.execute(q.replace('{t}', s.name)).fetchone()) for q in qs]
        try: got = [text(r) for r in L.ice('; '.join(qs).replace('{t}', 'd.' + s.name)) if r[0] != 'c']
        except RuntimeError as e: s.say('REFUSED', 'extremes', str(e)); return
        bad = [(q, a, b) for q, a, b in zip(qs, want, got) if a != b] if len(want) == len(got) else [('not as many answers', len(want), len(got))]
        s.say('WRONG' if bad else 'right', 'extremes', f'{len(bad)} of {len(qs)}: {bad[:3]}')

    def places(s, tracked):
        """The virtual columns of iceblood are Spark's metadata columns, with filters on them too."""
        more = ', _row_id, _last_updated_sequence_number' if tracked else ''; row = lambda r: tuple(re.sub('^file:/+', '/', str(x)) for x in r)
        want = sorted(map(row, L.spark(f'select k, _file, _pos{more} from d.{s.name}'))); some = want[len(want) // 2] if want else None; bad = []
        ask = lambda where, keep: bad.append(where or 'all rows') if sorted(map(row, L.ice(f'select k, filename, file_row_number{more} from d.{s.name}{where}'))) != [r for r in want if keep(r)] else None
        try:
            ask('', lambda r: True)
            if some: ask(f" where filename like '%{os.path.basename(some[1])}'", lambda r: r[1] == some[1]); ask(f' where file_row_number < {some[2]}', lambda r: int(r[2]) < int(some[2]))
            if some and tracked: ask(f' where _row_id in ({some[3]}, {want[0][3]})', lambda r: r[3] in (some[3], want[0][3])); ask(f' where _last_updated_sequence_number >= {some[4]}', lambda r: int(r[4]) >= int(some[4]))
        except RuntimeError as e: s.say('REFUSED', 'virtual', str(e)); return
        s.say('WRONG' if bad else 'right', 'virtual', f'{bad[:3]}')

    def lineage(s):
        """Version 3: ids are unique, a row keeps its own for good, and its sequence number is that of the commit that last changed it: rows that are other ones now have a new one, and those that
        `still` says weren't touched (all with True) have their old one, wherever they were moved."""
        r = L.spark(f'select k, _row_id, _last_updated_sequence_number from d.{s.name}'); twice = Counter(k for k, _, _ in r); now = {k: (i, n) for k, i, n in r if twice[k] == 1}
        ok = len({i for _, i, _ in r}) == len(r) and all(i is not None and n is not None for _, i, n in r); both = [k for k in now if k in s.ids]; moved = [k for k in both if s.ids[k][0] != now[k][0]]
        back = [k for k in both if s.ids[k][1] > now[k][1]]; kind = s.columns; rest = text([(c, y) for c, y in kind if c != 'k'])
        rows = {k: tuple(v) for k, *v in D.execute(f'select k, {rest} from {s.name}').fetchall()}
        old = [k for k in both if s.kind == kind and rows[k] != s.rows.get(k, rows[k]) and now[k][1] <= s.seq]; new = [k for k in both if (s.still is True or s.still and k in s.still) and now[k][1] != s.ids[k][1]]
        if s.what.startswith('create or replace'): moved = back = old = new = []
        s.say('right' if ok and not (moved or back or old or new) else 'WRONG', 'row ids', f'unique {ok}, new ids for {moved[:3]}, older sequence numbers for {back[:3]}, changed rows with their old one {old[:3]}, others with a new one {new[:3]}')
        s.ids = now; s.rows = rows; s.kind = kind; s.seq = max((x.get('sequence-number', 0) for x in s.meta['snapshots']), default=0)
