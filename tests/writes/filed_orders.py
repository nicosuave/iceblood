"""Whether files are sorted as they say. filed_orders.py ICEBLOOD SEED ROUNDS

INSERT, CREATE TABLE AS, COPY and compaction write random rows with a random ORDER BY, also into partitions, several files and with little memory. Each Parquet file whose footer
has sorting_columns, or whose manifest entry has a sort_order_id, has to have its rows in that order, by PyArrow's values. Every plain key has to be named, and none that isn't stored as it is
sorted: enums, collations, expressions. Then ORDER BY over the table is compared with the same over a union, which is always sorted."""
import collections, glob, os, random, shutil, subprocess, sys, tempfile
import pyarrow.parquet as pq

BIN, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); W = tempfile.mkdtemp(prefix="filed-orders-")
bad, seen = 0, collections.Counter()


def ice(q, memory=2000):
    r = subprocess.run([BIN, "--no-init", "--folder", W, "--memory", str(memory), "--temp", W + "/temp", q], capture_output=True, text=True)
    if r.returncode: raise SystemExit(f"seed {SEED}: {q}\n{r.stderr[-1500:]}")
    return r.stdout.splitlines()


def wrong(*what):
    global bad
    bad += 1; print(f"seed {SEED} WRONG", *what, flush=True)


# Name, type, value, and whether files have it in the order in which a query sorts it.
COLUMNS = [("a", "int", "(h(1) % {n})::int", True), ("b", "bigint", "h(2) % 7", True), ("s", "varchar", "'k' || (h(3) % 1000)", True), ("d", "double", "case when h(4) % 50 = 0 then 'nan'::double else (h(4) % 1000) / 8 end", True),
           ("t", "timestamp", "timestamp '2020-01-01' + to_seconds(h(5) % 5000)", True), ("m", "decimal(12,2)", "((h(6) % 900) / 4)::decimal(12,2)", True), ("e", "enum('sad', 'ok', 'happy')", "(['sad', 'ok', 'happy'])[1 + h(7) % 3]", False),
           ("c", "varchar collate nocase", "chr((65 + h(8) % 26 + 32 * (h(9) % 2))::int)", False), ("l", "bigint[]", "[h(10) % 5, 1]", False)]


def key(v, falls, first):
    """A value's place in an order, as a key for sorted()."""
    if v is None: return (0 if first else 2, 0)
    x = (1, (1, 0) if isinstance(v, float) and v != v else (0, v))
    return x if not falls else (1, Falling(x))


class Falling:
    def __init__(s, x): s.x = x
    def __lt__(s, o): return o.x < s.x
    def __eq__(s, o): return o.x == s.x


def is_sorted(table, by):
    cols = [[key(v, falls, first) for v in table.column(n).to_pylist()] for n, falls, first in by]
    rows = list(zip(*cols)); return all(not rows[i + 1] < rows[i] for i in range(len(rows) - 1))


def claims(path):
    """What the footer says, and None where row groups differ."""
    m = pq.ParquetFile(path).metadata; out = None
    for g in range(m.num_row_groups):
        x = [(m.row_group(g).column(s.column_index).path_in_schema, s.descending, s.nulls_first) for s in m.row_group(g).sorting_columns]
        if out is not None and out != x: wrong(path, "row groups say different orders")
        out = x
    return out or []


def look(files, want, what, table_order=None):
    for f in files:
        said = claims(f)
        if said != want: wrong(what, "says", said, "not", want)
        if said and not is_sorted(pq.ParquetFile(f).read(columns=[n for n, *_ in said]), said): wrong(what, os.path.basename(f), "isn't sorted by", said)
        seen["files"] += 1; seen["with an order"] += bool(said)


for i in range(ROUNDS):
    n = R.choice([1, 50, 3000, 60_000, 400_000]); small = R.random() < .3
    h = lambda k: f"(hash(i + {k * 1000003}) % 1000000007)::bigint"
    used = [c for c in COLUMNS if R.random() < .7] or COLUMNS[:1]; R.shuffle(used)
    def value(c):
        x = c[2].format(n=n)
        while "h(" in x.replace("hash(", ""):
            at = next(k for k in range(len(x)) if x.startswith("h(", k) and (k == 0 or x[k - 1] != "s")); end = x.index(")", at); x = x[:at] + h(int(x[at + 2:end])) + x[end + 1:]
        return f"case when {h(99 + ord(c[0]))} % 9 = 0 then null else {x} end" if R.random() < .5 else x
    rows = "select " + ", ".join(f"({value(c)})::{c[1].split(' collate')[0]} as {c[0]}" for c in used) + f" from range({n}) r(i)"
    order = [(c, R.random() < .4, R.random() < .5) for c in R.sample(used, R.randint(1, min(3, len(used)))) if c[0] != "l"]
    if not order: continue
    text = lambda ks: ", ".join(f"{c[0]} {'desc' if f else 'asc'} nulls {'first' if z else 'last'}" for c, f, z in ks)
    # The columns come from a table, or are computed by the query that sorts them, before the text has its collation.
    direct = R.random() < .4
    # An expression ends the list too.
    odd = R.random() < .15; limit = f" limit {n // 2 + 1}" if R.random() < .2 else ""
    plain = []
    for c, f, z in order:
        if not c[3] and not (direct and c[0] == "c"): break
        plain.append((c[0], f, z))
    asked = ("abs(hash(" + order[0][0][0] + ")::hugeint), " if odd else "") + text(order)
    want = [] if odd else plain
    part = R.choice([c[0] for c in used if c[0] in "bs"] or [None]) if R.random() < .4 else None
    memory = 150 if small else 2000
    # COPY keeps no collation, so there the column is sorted as it is stored.
    typed = ", ".join(f"{c[0]} {c[1]}" for c in used)
    ice(f"create table src{i} ({typed}); insert into src{i} {rows}")
    q = f"{rows if direct else f'select * from src{i}'} order by {asked}{limit}"
    # Into a table, which may have an order of its own.
    own = [(a, f, z != (R.random() < .3)) for a, f, z in plain[:R.randint(1, len(plain))]] if plain and R.random() < .6 else None
    ice(f"create table t{i} ({typed})" + (f" partitioned by ({part})" if part else "") + f" with ('write.target-file-size-bytes' = '{R.choice([50_000, 1_000_000, 500_000_000])}')")
    if own: ice(f"alter table t{i} write ordered by {', '.join(f'{a} ' + ('desc' if f else 'asc') + ' nulls ' + ('first' if z else 'last') for a, f, z in own)}")
    ice(f"insert into t{i} {q}", memory)
    files = [x for x in ice(f"select file_path || '|' || coalesce(sort_order_id, -1) from t{i}.files")[1:] if "time_us" not in x]
    path = lambda u: u.replace("file://", "")
    look([path(x.split("|")[0]) for x in files], want, f"round {i} INSERT {asked} own {own} part {part}")
    for x in files:
        named = int(x.split("|")[1]); holds = bool(own) and [k[:2] for k in want[:len(own)]] == [k[:2] for k in own]
        # Where nulls go says nothing about a file without any.
        if holds and want[:len(own)] != own: holds = all(pq.read_table(path(x.split("|")[0]), columns=[k[0]]).column(0).null_count == 0 for k, o in zip(want, own) if k != o)
        if (named > 0) != holds: wrong(f"round {i} order {named} for {own}, rows by {want}")
        seen["with the table's order"] += named > 0
    ask = text(order); names = ", ".join(c[0] for c, *_ in order)
    for tail in ("", " limit 20"):
        # A union's rows are always sorted.
        x, y = (ice(f"select {names} from {source} order by {ask}{tail}") for source in (f"t{i}", f"(select * from t{i} union all select * from t{i} where false)"))
        # Letters that a collation takes for equal come in any order.
        cut = lambda v: [r.lower() for r in v if "time_us" not in r]
        if cut(x) != cut(y): wrong(f"round {i} reads another order by {ask}{tail}")
    # A sorted compaction names every key up to one with a collation. An enum is sorted by its text there.
    kept = []
    for c, f, z in order:
        if c[0] == "c": break
        kept.append((c[0], f, z))
    sort = ", ".join(f"{c[0]} {'desc' if f else 'asc'} nulls {'first' if z else 'last'}" for c, f, z in order); ruled = R.random() < .5
    if ruled: ice(f"alter table t{i} write ordered by {sort}")
    ice(f"call rewrite_data_files('t{i}', strategy => 'sort', options => map('rewrite-all', 'true')" + ("" if ruled else f", sort_order => '{sort}'") + ")", memory)
    files = [x for x in ice(f"select file_path || '|' || coalesce(sort_order_id, -1) from t{i}.files")[1:] if "time_us" not in x]
    look([path(x.split("|")[0]) for x in files], kept, f"round {i} compaction by {sort}")
    # The table may have had this order already.
    if ruled or kept != own:
        for x in files:
            if (int(x.split("|")[1]) > 0) != (ruled and len(kept) == len(order)): wrong(f"round {i} order {x} after a compaction by {sort}")
    # COPY to files.
    d = f"{W}/copy{i}"; opts = ", ".join(["format parquet"] + ([f"partition_by ({part})"] if part else R.choice([[], ["per_thread_output true"], ["file_size_bytes 100000"]])))
    ice(f"copy ({q}) to '{d}' ({opts})", memory)
    got = [d] if os.path.isfile(d) else glob.glob(d + "/**/*.parquet", recursive=True)
    look(got, [k for k in want if k[0] != part], f"round {i} COPY {asked} {opts}")
    ice(f"drop table src{i}; drop table t{i}"); shutil.rmtree(d, ignore_errors=True)
print(f"seed {SEED}: {dict(seen)}, {bad} wrong"); shutil.rmtree(W); sys.exit(bad > 0)
