"""A timestamp column's bounds as Iceberg's Java `add_files` records them for a file of milliseconds: the footer's
numbers unscaled, so 1000 times too small (apache/iceberg 19319, open). Shows that filters then lose rows and that
`repair_table` brings them back.

usage: java_bounds.py ICEBLOOD"""
import datetime,json,os,shutil,struct,subprocess,sys,tempfile
import pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.io.pyarrow import PyArrowFileIO
from pyiceberg.manifest import write_manifest,write_manifest_list
from pyiceberg.table import StaticTable

binary=os.path.abspath(sys.argv[1]); home=tempfile.mkdtemp(prefix='iceblood-bounds-'); TS=2

def run(sql):
    done=subprocess.run([binary,'--no-init','--folder',f'{home}/lake',sql],capture_output=True,text=True)
    if done.returncode: sys.exit(f'{sql}\n{done.stderr}')
    return done.stdout.splitlines()

def count(): return int(run("SELECT count(*) FROM m WHERE ts >= TIMESTAMP '2024-01-10'")[1])

try:
    os.makedirs(f'{home}/lake')
    times=[datetime.datetime(2024,1,1)+datetime.timedelta(hours=i) for i in range(1000)]
    pq.write_table(pa.table({'id':pa.array(range(1000),pa.int64()),'ts':pa.array(times,pa.timestamp('ms'))}),f'{home}/a.parquet')
    run('CREATE TABLE m (id BIGINT, ts TIMESTAMP)'); run(f"CALL system.add_files('m', '{home}/a.parquet')")
    right=sum(t>=datetime.datetime(2024,1,10) for t in times); ours=count()
    meta=f'{home}/lake/m/metadata'; io=PyArrowFileIO()
    newest=max((f'{meta}/{n}' for n in os.listdir(meta) if n.endswith('.metadata.json')),key=lambda p: json.load(open(p))['last-sequence-number'])
    table=StaticTable.from_metadata(newest); snap=table.current_snapshot(); version=table.metadata.format_version
    entries=[e for m in snap.manifests(io) for e in m.fetch_manifest_entry(io)]
    for e in entries:
        for bounds in (e.data_file.lower_bounds,e.data_file.upper_bounds): bounds[TS]=struct.pack('<q',struct.unpack('<q',bounds[TS])[0]//1000)
    with write_manifest(version,table.spec(),table.schema(),io.new_output(f'{meta}/java.avro'),snap.snapshot_id,'deflate') as w:
        for e in entries: w.add_entry(e)
    listed=snap.manifest_list; os.remove(listed.removeprefix('file://'))
    with write_manifest_list(version,io.new_output(listed),snap.snapshot_id,None,snap.sequence_number,'deflate') as l: l.add_manifests([w.to_manifest_file()])
    java=count()
    run("CALL system.repair_table(table => 'm', repair_column_metrics => true)"); repaired=count()
    print(f'rows that match {right}; iceblood add_files {ours}; Java bounds {java}; after repair_table {repaired}')
    if ours!=right or repaired!=right: sys.exit('wrong count')
finally: shutil.rmtree(home,ignore_errors=True)
