"""What iceblood does today where other lakehouse engines do something else: estimates after an append, memory of
grouping and joining tables that are partitioned by the key, and manifest decoding by worker count.

usage: measure.py ICEBLOOD [ROWS]"""
import json,os,re,shutil,subprocess,sys,tempfile
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyiceberg.manifest import DataFile,ManifestEntry,ManifestEntryStatus,write_manifest,write_manifest_list
from pyiceberg.table import StaticTable

binary=os.path.abspath(sys.argv[1]); rows=int(sys.argv[2]) if len(sys.argv)>2 else 8_000_000
PARTS=16
home=tempfile.mkdtemp(prefix='iceblood-lakehouse-')

def run(sql,*options):
    done=subprocess.run([binary,'--no-init','--folder',home,'--workers','4',*options,sql],capture_output=True,text=True)
    if done.returncode or done.stderr.startswith('iceblood:'): sys.exit(f'{sql}\n{done.stderr}')
    return done.stdout

def number(sql): return int(run(sql).splitlines()[1])
def analyze(sql,*options): return run('EXPLAIN ANALYZE '+sql,*options)
def pick(text,pattern): return re.search(pattern,text).group(1)

def expected():
    """Groups expected and found by a grouping on an integer and a text column."""
    line=pick(analyze('SELECT p, name, count(*) FROM a GROUP BY ALL'),r'into groups by .*?aggregates: 1 +(.*)')
    return line.split()[:2]

def estimates():
    run("CREATE TABLE a AS SELECT range%5 AS p, 'k' || ((range*31)%500000)::VARCHAR AS name FROM range(1000000)")
    print('expected groups without statistics, and groups:',*expected())
    run("CALL system.compute_table_stats('a')")
    print('with statistics:',*expected())
    run("INSERT INTO a SELECT 1, 'k1'")
    print('after appending one row:',*expected())

def partitions():
    run(f"CREATE TABLE g PARTITIONED BY (b) AS SELECT range%{PARTS} AS b, 'user-' || ((range*7919)%{rows//2})::VARCHAR AS u, range%97 AS x FROM range({rows})")
    run(f"CREATE TABLE h PARTITIONED BY (b) AS SELECT range%{PARTS} AS b, 'user-' || range::VARCHAR AS u, range%7 AS y FROM range({rows//2})")
    group='SELECT sum(n) FROM (SELECT b, u, count(DISTINCT x) AS n FROM g {} GROUP BY b, u)'
    join='SELECT count(*) FROM g JOIN h ON g.b = h.b AND g.u = h.u {}'
    for name,sql,where in (('grouping',group,'WHERE b = {}'),('join',join,'WHERE g.b = {}')):
        whole=number(sql.format('')); parts=sum(number(sql.format(where.format(i))) for i in range(PARTS))
        if whole!=parts: sys.exit(f'{name}: {whole} in one pass, {parts} by partition')
        for label,text in (('whole',''),('one partition',where.format(3))):
            out=analyze(sql.format(text))
            print(f"{name}, {label}: {pick(out,r'memory: (.*?) at most')} at most, {pick(out,r'rows in (.*? ms)')}")

def manifests():
    run("CREATE TABLE t AS SELECT range AS id, range%1000 AS a, 'n' || (range%5000)::VARCHAR AS s, range%7 AS c FROM range(100000)")
    meta=f'{home}/t/metadata'; io=PyArrowFileIO()
    newest=max((n for n in os.listdir(meta) if n.endswith('.metadata.json')),key=lambda n: os.path.getmtime(f'{meta}/{n}'))
    doc=json.load(open(f'{meta}/{newest}')); table=StaticTable.from_metadata(f'{meta}/{newest}')
    snap=table.current_snapshot(); version=table.metadata.format_version
    old=[e.data_file for m in snap.manifests(io) for e in m.fetch_manifest_entry(io)]
    for count,files in ((1,20_000),(40,500)):
        name=f'm{count}'; at=f'{home}/{name}/metadata'; os.makedirs(at); made=[]
        for k in range(count):
            with write_manifest(version,table.spec(),table.schema(),io.new_output(f'{at}/{k}.avro'),snap.snapshot_id,'deflate') as w:
                for i in range(files): w.add_entry(ManifestEntry.from_args(status=ManifestEntryStatus.ADDED,snapshot_id=snap.snapshot_id,sequence_number=1,file_sequence_number=1,data_file=old[i%len(old)]))
            made.append(w.to_manifest_file())
        with write_manifest_list(version,io.new_output(f'{at}/list.avro'),snap.snapshot_id,None,1,'deflate') as w: w.add_manifests(made)
        new=dict(doc,location=f'{home}/{name}'); new['snapshot-log']=[]; new['metadata-log']=[]
        new['snapshots']=[dict(s,**{'manifest-list':f'{at}/list.avro','sequence-number':1}) for s in doc['snapshots'] if s['snapshot-id']==snap.snapshot_id]
        json.dump(new,open(f'{at}/v1.metadata.json','w')); open(f'{at}/version-hint.text','w').write('1')
        for workers in ('1','4'):
            best=min(float(pick(analyze(f'SELECT max(c) FROM {name} WHERE id < 0','--workers',workers),r'read statistics ([\d.,]+) ms').replace(',','')) for _ in range(5))
            print(f'{count*files} files in {count} manifests, {workers} workers: {best} ms (best of 5)')

try: estimates(); partitions(); manifests()
finally: shutil.rmtree(home,ignore_errors=True)
