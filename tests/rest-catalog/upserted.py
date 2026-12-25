"""upserted.py ICEBLOOD SEED ROUNDS: one server over a REST catalog while other processes commit upserts (data and equality deletes in one
snapshot, by one or two columns, within partitions or not), rows, position deletes, updates, compactions, rollbacks and changes of columns, or put
another table in the place of one, or tag and expire snapshots. Queries read current and earlier snapshots, also while a commit is being made, and
are compared with DuckDB. Checks what the server keeps: deleted keys to which later ones are added, and metadata on which it plans while it asks the
catalog. Needs moto_server.
With TWICE=8 tables also get data files that they have already, under another sequence number, which only queries and equality deletes handle.
With V3=1 the tables have format version 3, so that iceblood's deletes are deletion vectors.
With PLACES=1 the catalog is one of S3 Tables, whose metadata files are read by their ends, and are odd: see odd() in ../writes/rest_catalog.py."""
import os, random, sys, threading, time, urllib.error, urllib.request, uuid
import duckdb, pyarrow as pa, pyarrow.parquet as pq
import s3_tables, unchanged as u
from pyiceberg.catalog.rest import RestCatalog
from pyiceberg.manifest import (DataFile, DataFileContent, FileFormat, ManifestContent, ManifestEntry, ManifestEntryStatus, ManifestListWriterV2, ManifestWriterV2)
from pyiceberg.table.refs import SnapshotRefType
from pyiceberg.table.snapshots import Operation, Snapshot, Summary
from pyiceberg.table.update import AddSnapshotUpdate, AssertRefSnapshotId, SetSnapshotRefUpdate
from pyiceberg.typedef import Record

SEED, ROUNDS, V3 = int(sys.argv[2]), int(sys.argv[3]), bool(os.environ.get("V3"))
R, db = random.Random(SEED), duckdb.connect()
wrong = asked = made = raced = 0


class Deletes(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta, "content": "deletes"}


def lineage(md):
    """More ids than the snapshot has rows, which leaves a gap."""
    return {"first_row_id": md.next_row_id or 0, "added_rows": 10**6} if V3 else {}


class Table:
    """What there should be: the rows of the table and of its snapshots, as tables of DuckDB."""
    def __init__(t, name):
        t.name, t.n = name, 0
        t.new()

    def new(t):
        global made
        t.part, t.n, t.old, t.tags, t.key = R.random() < .4, t.n + 1, [], [], R.choice(["a::bigint", "a::bigint * 70000000000 - 900000000000000", "a::int"])
        t.cols, t.span, t.id = ["k", "w", "p", "v"], R.choice([3000, 60000, 300000]), 0
        t.raw, t.off, t.odd = {}, [], set()
        made += 1
        w.run(f"drop table if exists {t.name}; create table {t.name} (k {'int' if 'int' in t.key.split('::')[1] and 'big' not in t.key else 'bigint'}, w varchar, p int, v bigint){' partitioned by (p)' if t.part else ''}{V3 * " with ('format-version' = '3')"}")
        db.execute(f"create or replace table {t.name} as select 1::bigint k, ''::varchar w, 1::int p, 1::bigint v limit 0")
        t.insert(R.choice([5000, 80000]))

    def rows(t, n):
        """New rows, of which many have keys that others had."""
        t.id += 1
        s, lo = R.randrange(10**6), R.choice([0, 0, 0, -50, t.span])
        db.execute(f"""create or replace temp table fresh as select case when hash(x, {s}, 1) % 50 = 0 then null else {t.key.replace('a::', 'a::hugeint::')} end::bigint k,
          case when hash(x, {s}, 2) % 50 = 0 then null else {R.choice(["'w' || hash(x, %d, 3) %% %d" % (s, t.span), "'w' || a"])} end w, (hash(x, {s}, 4) % 3)::int p, (x::bigint + {t.id * 1000000}) * 1000 v
          from (select range x, ({lo} + hash(range, {s}) % {R.choice([t.span, t.span, t.span // 50])})::bigint a from range({n})) r""")

    def add(t, col="k, w, p, v"):
        db.execute(f"insert into {t.name} ({col}) select * from fresh")

    def insert(t, n):
        t.rows(n)
        if n > 400: t.commit([])
        else: w.run(f"insert into {t.name} (k, {t.cols[1]}, p, v) values " + ", ".join(str(tuple("null" if x is None else x for x in r)).replace("'null'", "null") for r in db.execute("from fresh").fetchall()))
        t.add(f"k, {t.cols[1]}, p, v")

    def upsert(t):
        keys = R.choice([["k"], ["k"], ["w"], ["w"], ["k", "w"]])
        t.rows(R.choice([1, 20, 300, 5000, 40000]))
        if R.random() < .3: db.execute("create or replace temp table gone as select * from fresh union all select k, w, (p + 1) % 3, v from fresh")
        else: db.execute("create or replace temp table gone as from fresh")
        if R.random() < .2: db.execute("delete from fresh")
        t.commit(keys)
        at = ["k" if x == "k" else t.cols[1] for x in keys] + (["p"] if t.part else [])
        db.execute(f"delete from {t.name} t where exists (select 1 from gone g where " + " and ".join(f"t.{x} is not distinct from g.{'w' if x == t.cols[1] else x}" for x in at) + ")")
        t.add(f"k, {t.cols[1]}, p, v")

    def commit(t, keys):
        """A snapshot with the rows of `fresh`, and a file of deletes for the `keys` of `gone`."""
        it = lake.load_table(("default", t.name)); md, io = it.metadata, it.io
        now, sid = md.current_snapshot(), R.getrandbits(62)
        ids = {f.name: f.field_id for f in it.schema().fields}
        ids["w"] = ids[t.cols[1]]; types = {f.name: f.field_type for f in it.schema().fields}
        seq = md.last_sequence_number + 1

        def file(rows, cols, part, deletes):
            schema = pa.schema([pa.field(t.cols[1] if c == "w" else c, pa.string() if c == "w" else pa.int32() if c == "p" or c == "k" and str(types["k"]) == "int" else pa.int64(), metadata={"PARQUET:field_id": str(ids[c])}) for c in cols])
            tab = rows.rename_columns(schema.names).cast(schema)
            path = f"{md.location}/data/{uuid.uuid4()}.parquet"
            if not deletes: t.raw[path] = (f'raw{len(t.raw)}_{t.name}_{t.n}', part); db.register('now_', rows); db.execute(f'create or replace table {t.raw[path][0]} as select k::bigint k, w, p, v from now_')
            with io.new_output(path).create() as o: pq.write_table(tab, o, use_dictionary=R.random() < .6, row_group_size=R.choice([700, 100000]))
            return ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=sid, data_file=DataFile.from_args(content=DataFileContent.EQUALITY_DELETES if deletes else DataFileContent.DATA, file_path=path, file_format=FileFormat.PARQUET,
                partition=Record(part) if t.part else Record(), record_count=len(tab), file_size_in_bytes=len(io.new_input(path)), **({"equality_ids": [ids[c] for c in cols]} if deletes else {})))

        files = {False: [], True: []}
        for deletes, source, cols in ((False, "fresh", ["k", "w", "p", "v"]), (True, "gone", keys)):
            if not cols: continue
            for part in range(3) if t.part else [None]:
                rows = db.sql(f"select {'distinct' if deletes else ''} {', '.join(cols)} from {source} {'' if part is None else f'where p = {part}'}").to_arrow_table()
                if len(rows): files[deletes].append(file(rows, cols, part, deletes))
        have = list(now.manifests(io)) if now else []
        for deletes, some in files.items():
            if not some: continue
            with (Deletes if deletes else ManifestWriterV2)(md.spec(), md.schema(), io.new_output(f"{md.location}/metadata/{uuid.uuid4()}-m.avro"), sid, "gzip") as mw:
                for e in some: mw.add_entry(e)
            have.append(mw.to_manifest_file())
        path = f"{md.location}/metadata/snap-{sid}.avro"
        with ManifestListWriterV2(io.new_output(path), sid, now.snapshot_id if now else None, seq, "gzip") as lw: lw.add_manifests(have)
        s = Snapshot(snapshot_id=sid, parent_snapshot_id=now.snapshot_id if now else None, sequence_number=seq, timestamp_ms=max(int(time.time() * 1000), md.last_updated_ms + 1), manifest_list=path, summary=Summary(Operation.OVERWRITE if files[True] else Operation.APPEND), schema_id=md.current_schema_id, **lineage(md))
        lake.commit_table(it, (AssertRefSnapshotId(ref="main", snapshot_id=now.snapshot_id if now else None),), (AddSnapshotUpdate(snapshot=s), SetSnapshotRefUpdate(ref_name="main", type="branch", snapshot_id=sid)))

    def files(t, how):
        """Takes a data file out of the table, puts one back that was, both at once, or adds one that is there a second time."""
        it = lake.load_table(("default", t.name)); md, io = it.metadata, it.io
        now, sid = md.current_snapshot(), R.getrandbits(62); seq = md.last_sequence_number + 1
        if not now: return
        ms = now.manifests(io); old = [e for m in ms for e in m.fetch_manifest_entry(io, discard_deleted=True)]
        mine = [e for e in old if e.data_file.content == DataFileContent.DATA and e.data_file.file_path in t.raw and e.data_file.file_path not in t.odd]
        out, add = [], []
        if how in ("out", "again") and mine: out = [R.choice(mine)]
        if how == "back" and t.off: add = [t.off.pop(R.randrange(len(t.off)))]
        if how == "again": add = [e.data_file for e in out]
        if how == "twice" and mine: add = [R.choice(mine).data_file]; t.odd.add(add[0].file_path)
        if not out and not add: return
        if how == "out": t.off.append(out[0].data_file)
        have = []
        # PyIceberg's writer would lose the places of deletion vectors.
        if V3: have = [m for m in ms if m.content == ManifestContent.DELETES]
        for content, cls in ((DataFileContent.DATA, ManifestWriterV2), (None, Deletes))[:1 if V3 else 2]:
            keep = [e for e in old if (e.data_file.content == DataFileContent.DATA) == (content is not None) and not any(e is x for x in out)]
            if not keep and not (content is not None and add): continue
            with cls(md.spec(), md.schema(), io.new_output(f"{md.location}/metadata/{uuid.uuid4()}-m.avro"), sid, "gzip") as mw:
                for e in keep: mw.existing(e)
                if content is not None:
                    for f in add: mw.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=sid, data_file=f))
            have.append(mw.to_manifest_file())
        path = f"{md.location}/metadata/snap-{sid}.avro"
        with ManifestListWriterV2(io.new_output(path), sid, now.snapshot_id, seq, "gzip") as lw: lw.add_manifests(have)
        s = Snapshot(snapshot_id=sid, parent_snapshot_id=now.snapshot_id, sequence_number=seq, timestamp_ms=max(int(time.time() * 1000), md.last_updated_ms + 1), manifest_list=path, summary=Summary(Operation.OVERWRITE), schema_id=md.current_schema_id, **lineage(md))
        lake.commit_table(it, (AssertRefSnapshotId(ref="main", snapshot_id=now.snapshot_id),), (AddSnapshotUpdate(snapshot=s), SetSnapshotRefUpdate(ref_name="main", type="branch", snapshot_id=sid)))
        for e in out: db.execute(f"delete from {t.name} where v in (select v from {t.raw[e.data_file.file_path][0]})")
        for f in add: db.execute(f"insert into {t.name} (k, {t.cols[1]}, p, v) from {t.raw[f.file_path][0]}")

    def noted(t):
        """Keeps what is in the newest snapshot for later questions about it."""
        now = lake.load_table(("default", t.name)).metadata.current_snapshot()
        if not now or any(s == now.snapshot_id for s, _, _ in t.old): return
        name = f"{t.name}_{t.n}_{len(t.old)}_{made}"
        db.execute(f"create table {name} as from {t.name}")
        t.old.append((now.snapshot_id, name, list(t.cols)))


def change(t):
    kind = R.choice(["upsert"] * 9 + ["insert", "insert", "large", "delete", "delete", "update", "compact", "compact", "rename", "add", "replace", "back", "back", "tag", "tag", "expire"] + ["file out", "file back", "file back", "file again", "file again", "widen"] * 2 + ["file twice"] * int(os.environ.get("TWICE", "0")))
    # Position deletes reach only one of two entries of a file, on main too.
    if t.odd and kind in ('delete', 'update'): kind = 'upsert'
    run = lambda q: (w.run(q.replace("T ", t.name + " ")), db.execute(q.replace("T ", t.name + " ")))
    if kind == "upsert": t.upsert()
    elif kind == "insert": t.insert(R.choice([1, 30]))
    elif kind == "large": t.insert(R.choice([3000, 50000]))
    elif kind == "delete": run("delete from T " + R.choice([f"where v % 97 = {R.randrange(97)}", f"where p = {R.randrange(3)} and v % 5 = 1", f"where k is null", f"where {t.cols[1]} like '%7{R.randrange(10)}'"]))
    elif kind == "update": run("update T " + R.choice([f"set v = v + 1 where v % 211 = {R.randrange(211)}", f"set {t.cols[1]} = 'new', v = v + 1 where v % 911 = 5", f"set k = k + 1, v = v + 1 where v % 503 = 7"]))
    elif kind == "compact": w.run(f"call system.rewrite_data_files(table => 'default.{t.name}'" + R.choice(["", ", options => map('rewrite-all', 'true')"]) + ")")
    elif kind == "rename":
        new = f"w{R.randrange(10**6)}"
        run(f"alter table T rename column {t.cols[1]} to {new}"); t.cols[1] = new
    elif kind == "add":
        if len(t.cols) == 4: run("alter table T add column extra int"); t.cols.append("extra")
        else: run("alter table T drop column extra"); t.cols.pop()
    elif kind == "replace": t.new()
    elif kind == "back":
        same = [x for x in t.old[:-1] if x[2] == t.cols]
        if not same: return kind
        s, name, _ = R.choice(same)
        w.run(f"call system.set_current_snapshot('default.{t.name}', {s})")
        db.execute(f"create or replace table {t.name} as from {name}"); t.off = []
        t.odd |= set(t.raw)
    elif kind.startswith('file '): t.files(kind[5:])
    elif kind == "widen":
        if 'big' not in t.key: w.run(f'alter table {t.name} alter column k type bigint'); t.key = 'a::bigint'
    elif kind == "tag" and t.old:
        x = R.choice(t.old)
        w.run(f"alter table {t.name} create tag g{made} as of version {x[0]}"); t.tags.append((f"g{made}", x))
    elif kind == "expire":
        w.run(f"call system.expire_snapshots(table => 'default.{t.name}', older_than => timestamp '2099-01-01', retain_last => {R.choice([1, 2, 5])})")
        left = {s.snapshot_id for s in lake.load_table(("default", t.name)).metadata.snapshots}
        gone.extend((t.name, x) for x in t.old if x[0] not in left)
        t.old = [x for x in t.old if x[0] in left]
        # Files that were taken out are deleted now.
        t.off = []
    return kind


def question(ts):
    """One for the server and the same for DuckDB."""
    t = R.choice(ts); o = [x for x in ts if x is not t] or [t]
    a, b, text = t.name, t.name, t.cols[1]
    if t.old and R.random() < .3:
        s, name, cols = R.choice(t.old)
        # An earlier snapshot is read by the names it had then.
        a, b, text = f"{t.name} at (version => {s})", name, cols[1]
        if t.tags and R.random() < .5: tag, (s, name, cols) = R.choice(t.tags); a, b, text = f"{t.name} at (tag => '{tag}')", name, cols[1]
    x, i = o[0], R.randrange(t.span)
    some = R.choice(["", "", f" where p = {i % 3}", f" where v % 7 = {i % 7}", f" where {text} = 'w{i}'", f" where {text} < 'w4'", " where k is null", f" where k > {R.choice([0, i])}"])
    key = R.choice(["k", text, "k", "k, " + text])
    if R.random() < .3: some += (" and " if some else " where ") + R.choice([f"k between {i} and {i + t.span // 3}", f"k % 5 <> {i % 5}", f"{text} >= 'w5'", f"k in (select k from {x.name} where v % 9000 = 0)", f"k is not null", f"(k < {i} or {text} = 'w{i}')", f"{text} is not null"])
    if R.random() < .35: q = R.choice([f"select {key}, v from T{some} order by {key.replace(',', ' desc nulls last,')} nulls first, v limit {R.choice([1, 20, 3000])}", f"select v from T{some} order by v limit 7", f"select count(*) from (select {key} from T{some} limit {R.choice([5, 2000])})",
        f"select {key}, count(*), sum(v) from T{some} group by all order by all limit 30", f"select count(*), count(distinct k), count(distinct {text}) from T{some}", f"select count(*), sum(a.v) from (select * from T{some}) a, (select * from T) b where a.v = b.v and a.k = b.k"])
    else: q = R.choice([f"select count(*), sum(v), max({text}), min(k) from T{some}", f"select count(*), sum(v), max({text}), min(k) from T{some}", f"select p, count(*), count(distinct k), count(distinct {text}) from T{some} group by p",
                  f"select sum(v), count({text}) from T{some}", f"select v, k from T{some} order by v desc limit 5", f"select count(*), sum(q.v), sum(y.v) from (select * from T{some}) q join {x.name} y on q.k = y.k",
                  f"select count(*) from T{some}", f"select count(*), sum(v) from (select * from T{some}) q where k in (select k from {x.name} where p = 1)"])
    return q.replace("from T", f"from {a}"), q.replace("from T", f"from {b}")


def answer(q):
    try: r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{w.serve}/v1/query", q.encode()), timeout=120)
    except urllib.error.HTTPError as e: return "error " + e.read().decode()[:300]
    t = pa.ipc.open_stream(r.read()).read_all()
    return text(zip(*(c.to_pylist() for c in t.columns)))


text = lambda rows: sorted(["NULL" if v is None else str(v) for v in x] for x in rows)
truth = lambda q: text(db.execute(q).fetchall())


def compare(q, mine, *more):
    global wrong, asked
    got = answer(q); asked += 1
    if got not in (want := [mine, *more]): wrong += 1; print("BAD", q, "\n  got ", str(got)[:300], "\n  want", str(want)[:600], "\n  after", kinds[-6:], flush=True)


with u.store() as at:
    if os.environ.get("PLACES"): w = s3_tables.Tables(at, os.path.abspath(sys.argv[1]), S3TABLES="yes", SNAPSHOTS=R.choice(["0", "150", "400"]), ODD=str(SEED))
    else: w = u.World(at, os.path.abspath(sys.argv[1]), **R.choice([{}, {}, {"ETAG": "weak"}, {"ETAG": "none"}, {"KEYS": "3600"}]))
    lake = RestCatalog("c", uri=f"http://127.0.0.1:{w.cat}{getattr(w, 'uri', '')}")
    kinds, gone = [], []
    try:
        ts = [Table("t"), Table("s")]
        for t in ts: t.noted()
        for _ in range(ROUNDS):
            t = R.choice(ts)
            qs = [question(ts) for _ in range(3)]
            for q, mine in qs:
                want = truth(mine)
                compare(q, want)
                if R.random() < .5:
                    # Others at the same time, each with what the ones before have left behind.
                    ths = [threading.Thread(target=compare, args=(q, want)) for _ in range(2)]
                    for th in ths: th.start()
                    for th in ths: th.join()
            if R.random() < .4:
                # Asked while the change is made: the answer is that of before or after, and after it only the latter.
                q = f"select count(*), sum(v), min(k) from {t.name}"
                before, got, on = truth(q), [], [True]
                def asking():
                    while on[0]: got.append(answer(q))
                th = threading.Thread(target=asking); th.start()
                try: kinds.append(change(t))
                finally: on[0] = False; th.join()
                after, order = truth(q), []
                raced += len(got)
                for g in got:
                    # A new table is made in several commits.
                    if kinds[-1] != "replace" and (g not in (before, after) or g == before != after and after in order): wrong += 1; print("BAD while", kinds[-1], g, before, after, flush=True)
                    order.append(g)
            else: kinds.append(change(t))
            made += 1
            t.noted()
            for q, mine in [(q, m) for q, m in qs if " at (" not in q and t.cols[1] in ("w", *[c for c in [t.cols[1]] if c in q]) and kinds[-1] not in ("rename", "replace")] + [question(ts) for _ in range(2)]:
                try: want = truth(mine)
                except duckdb.Error: continue
                compare(q, want)
            if gone and R.random() < .3:
                name, x = R.choice(gone)
                got = answer(f"select count(*), sum(v) from {name} at (version => {x[0]})")
                if not str(got).startswith("error") and got != truth(f"select count(*), sum(v) from {x[1]}"): wrong += 1; print("BAD expired", x, got)
        if hasattr(w, "uri"): print("loads, unchanged, places, refused:", w.counts())
    finally: w.close()
print(f"seed {SEED}: {asked} queries, {raced} during a commit, {made} changes, {wrong} wrong")
sys.exit(wrong > 0)
