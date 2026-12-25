"""listed_twice.py ICEBLOOD SEED ROUNDS: tables whose snapshots list a data file more than once, and files of which another writer's
position deletes leave no row, compared with a model in Python. PyIceberg's manifest writers add the entries and the deletes; DELETE and the
CALLs that rewrite files are iceblood's, in one session with queries before and after, because a session remembers which files are empty.
A statement may refuse such a table with "a data file", when entries lost different rows, but never answer wrongly. Needs pyiceberg."""
import json, os, random, subprocess, sys, tempfile, uuid
import pyarrow as pa, pyarrow.parquet as pq
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyiceberg.manifest import (DataFile, DataFileContent, FileFormat, ManifestContent, ManifestEntry, ManifestEntryStatus, ManifestListWriterV2, ManifestWriterV2)
from pyiceberg.table import StaticTable
from pyiceberg.typedef import Record

ICE, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R, W, io = random.Random(SEED), tempfile.mkdtemp(prefix="twice-"), PyArrowFileIO()
wrong = asked = refused = 0
POSITIONS = pa.schema([pa.field("file_path", pa.string(), False, {"PARQUET:field_id": "2147483546"}), pa.field("pos", pa.int64(), False, {"PARQUET:field_id": "2147483545"})])


class Deletes(ManifestWriterV2):
    def content(self): return ManifestContent.DELETES
    @property
    def _meta(self): return {**super()._meta, "content": "deletes"}


def ice(*statements):
    r = subprocess.run([ICE, "--no-init", "--folder", W, "; ".join(statements)], capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def commit(deletes, twice):
    """A snapshot with position delete files, each a list of (path, first, end), and with the data files `twice` once more."""
    d = f"{W}/t/metadata/"
    n = max(int(x[1:].split(".")[0]) for x in os.listdir(d) if x.endswith("metadata.json"))
    md = StaticTable.from_metadata(f"{d}v{n}.metadata.json").metadata
    now, sid, seq = md.current_snapshot(), R.getrandbits(62), md.last_sequence_number + 1
    ms, news = list(now.manifests(io)), []
    for runs in deletes:
        path = f"{W}/t/data/{uuid.uuid4()}.parquet"
        rows = sorted({(p, i) for p, lo, hi in runs for i in range(lo, hi)})
        pq.write_table(pa.table([[p for p, _ in rows], [i for _, i in rows]], schema=POSITIONS), path)
        news.append(DataFile.from_args(content=DataFileContent.POSITION_DELETES, file_path=path, file_format=FileFormat.PARQUET, partition=Record(), record_count=len(rows), file_size_in_bytes=os.path.getsize(path)))
    for kind, files in ((Deletes, news), (ManifestWriterV2, twice)):
        if not files: continue
        with kind(md.spec(), md.schema(), io.new_output(f"{d}{uuid.uuid4()}-m.avro"), sid, "gzip") as w:
            for f in files: w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED, snapshot_id=sid, data_file=f))
        ms.append(w.to_manifest_file())
    listed = f"{d}snap-{sid}.avro"
    with ManifestListWriterV2(io.new_output(listed), sid, now.snapshot_id, seq, "gzip") as w: w.add_manifests(ms)
    j, at = json.load(open(f"{d}v{n}.metadata.json")), md.last_updated_ms + 1
    j["snapshots"].append({"snapshot-id": sid, "parent-snapshot-id": now.snapshot_id, "sequence-number": seq, "timestamp-ms": at, "manifest-list": listed, "summary": {"operation": "overwrite"}, "schema-id": 0})
    j |= {"current-snapshot-id": sid, "last-sequence-number": seq, "last-updated-ms": at, "refs": {"main": {"snapshot-id": sid, "type": "branch"}}}
    json.dump(j, open(f"{d}v{n + 1}.metadata.json", "w"))
    open(d + "version-hint.text", "w").write(str(n + 1))


def data_files():
    """The data files by path, as DataFile, and how often each is listed."""
    d = f"{W}/t/metadata/"
    n = max(int(x[1:].split(".")[0]) for x in os.listdir(d) if x.endswith("metadata.json"))
    now = StaticTable.from_metadata(f"{d}v{n}.metadata.json").metadata.current_snapshot()
    all_ = [e.data_file for m in now.manifests(io) for e in m.fetch_manifest_entry(io) if e.data_file.content == DataFileContent.DATA]
    return {f.file_path: f for f in all_}


ASK = "select count(*) || ' ' || coalesce(sum(id), 0) || ' ' || coalesce(sum(id * id % 1013), 0) as said from t"
TOP = "select 'top ' || (select count(distinct rowid) from t) || ' ' || coalesce(string_agg(id, ' ' order by id), '') as said from (select id from t order by id limit 7)"
for turn in range(ROUNDS):
    ice("drop table if exists t")
    version = R.choice([2, 2, 3])
    code, _, why = ice(f"create table t with ('format-version' = '{version}') as select x::bigint id from range(300) r(x)", *([f"insert into t select x + 1000 from range(200) r(x)"] if R.random() < .5 else []))
    if code: sys.exit(why)
    # The rows left of each entry of a data file, by position.
    rows_of = lambda p: dict(enumerate(pq.read_table(p)["id"].to_pylist()))
    entries = [(p, rows_of(p)) for p in data_files()]
    log = []
    for step in range(R.randrange(3, 9)):
        expected = [x for _, s in entries for x in s.values()]
        want = lambda: (lambda xs: [f"{len(xs)} {sum(xs)} {sum(x * x % 1013 for x in xs)}", f"top {len(xs)} " + " ".join(map(str, xs[:7]))])(sorted(expected))
        files = data_files()
        if not files: break
        kind = R.choice(["twice", "positions", "positions", "all gone", "delete", "delete", "update", "merge deletes", "merge deletes", "rewrite"])
        # New position delete files aren't allowed in version 3, and PyIceberg can't write deletion vectors.
        if version == 3 and kind in ("positions", "all gone"): kind = "delete"
        p = R.choice(sorted(files))
        ids, change, keeps, plus = rows_of(p), None, lambda x: True, 0
        if kind == "twice": commit([], [files[p]]); entries.append((p, ids))
        elif kind in ("positions", "all gone"):
            cuts = [0, *sorted(R.sample(range(1, len(ids)), min(2, len(ids) - 1))), len(ids)] if len(ids) > 1 else [0, 1]
            runs = [(p, lo, hi) for lo, hi in zip(cuts, cuts[1:])]
            if kind == "positions": runs = runs[:-1] or runs
            commit([[r] for r in runs], [])
            for q, s in entries:
                for i in [i for _, lo, hi in runs for i in range(lo, hi) if q == p]: s.pop(i, None)
        elif kind == "delete":
            a, b = R.randrange(300), R.choice([1, 40, 300])
            change, keeps = f"delete from t where id between {a} and {a + b}", lambda x: not a <= x <= a + b
        elif kind == "update":
            (m, k), plus = R.choice([(97, 5), (3, 1)]), R.randrange(10**4, 10**6)
            change, keeps = f"update t set id = id + {plus} where id % {m} = {k}", lambda x: x % m != k
        elif kind == "merge deletes": change = "call system.rewrite_position_delete_files('t', options => map('rewrite-all', 'true'))"
        elif kind == "rewrite": change = "call system.rewrite_data_files('t'" + R.choice([")", ", options => map('rewrite-all', 'true'))"])
        log.append(change or f"{kind} {os.path.basename(p)[-10:]}")
        expected = [x for _, s in entries for x in s.values()]
        # The same session reads before, so that it knows which files are empty.
        was = want()
        code, out, why = ice(ASK, TOP, *([change] if change else []), ASK, TOP)
        if change and not code:
            moved = [x + plus for x in expected if not keeps(x)] if plus else []
            expected = [x for x in expected if keeps(x)] + moved
            # Files that iceblood wrote have no deletes yet.
            files, had = data_files(), {q for q, _ in entries}
            entries = [(q, {i: x for i, x in s.items() if keeps(x)}) for q, s in entries if q in files] + [(q, rows_of(q)) for q in files if q not in had]
        told = [x for x in out.splitlines() if x.startswith("top ") or x.count(" ") == 2 and x.replace(" ", "").replace("-", "").isdigit()]
        asked += 1
        if code:
            # Refused, which must leave the table as it was.
            refused += 1
            if "a data file" not in why or not change: wrong += 1; print("BAD seed", SEED, turn, f"v{version}", log, why[-300:], flush=True)
            told = told[:2] * 2
        if [x.strip() for x in told] != [x.strip() for x in was + want()]:
            wrong += 1
            print("BAD seed", SEED, "round", turn, f"v{version}", log, "\n  got ", told, "\n  want", was + want(), flush=True)
            break
print(f"seed {SEED}: {asked} steps, {refused} refused, {wrong} wrong")
sys.exit(wrong > 0)
