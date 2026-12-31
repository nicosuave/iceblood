"""sizes.py ICEBLOOD SEED TABLES: tables with random write.parquet.row-group-size-bytes, row-group-limit, row-group-size, page-size-bytes, page-row-limit
and dict-size-bytes, filled in storage order, sorted and partitioned, then changed and compacted. The headers of all pages are read here, and none may be
over a limit; when row-group-limit or row-group-size is set and nothing else ended a row group, at most one row group per file may be under it. PyArrow
and DuckDB read the files, and iceblood and PyIceberg the tables, against the rows that DuckDB made."""
import glob,os,random,shutil,subprocess,sys,tempfile
import duckdb,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.table import StaticTable
ICE,SEED,TABLES=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3])
rnd=random.Random(SEED); W=tempfile.mkdtemp(prefix='sizes-'); con=duckdb.connect()
COLS="i::BIGINT AS id, (h % 5)::INTEGER AS p, h::BIGINT AS wide, (h % 900)::INTEGER AS few, 'text ' || h AS words, 'one of ' || (h % 3000) AS names, (h % 1000000 / 100)::DECIMAL(30,2) AS amount, h % 3 = 0 AS flag, CASE WHEN h % 7 > 0 THEN h::DOUBLE END AS holes, [h % 10, h % 77] AS list"
def ice(sql):
    r=subprocess.run([ICE,'--no-init','--folder',W,sql],capture_output=True,text=True)
    if r.returncode: sys.exit(f'{sql}\n{r.stderr} (seed {SEED})')
    return [l for l in r.stdout.splitlines() if not l.startswith('time_us')]
def header(b,at):
    """The page header at `at`, in Thrift's compact protocol: its end, and its fields by number, structs as dicts."""
    def number():
        nonlocal at; x=s=0
        while True:
            c=b[at]; at+=1; x|=(c&127)<<s; s+=7
            if c<128: return x
    def struct():
        nonlocal at; out={}; k=0
        while b[at]:
            c=b[at]; at+=1; t=c&15
            if c>>4: k+=c>>4
            else: x=number(); k=(x>>1)^-(x&1)
            if t in(1,2): out[k]=t==1
            elif t in(4,5,6): x=number(); out[k]=(x>>1)^-(x&1)
            elif t==8: n=number(); out[k]=b[at:at+n]; at+=n
            elif t==12: out[k]=struct()
            else: sys.exit(f'type {t} in a page header')
        at+=1; return out
    return (h:=struct()) and (at,h)
def look(f,lim,seen):
    """Holds each row group, page and dictionary of `f` against its limit."""
    b=open(f,'rb').read(); m=pq.ParquetFile(f).metadata; under=0; byte_hit=False
    for g in range(m.num_row_groups):
        r=m.row_group(g); cs=[r.column(c) for c in range(r.num_columns)]
        size=sum(c.total_uncompressed_size if lim['plain'] else c.total_compressed_size for c in cs); seen['groups']+=1
        if size>lim['group'] and r.num_rows>100: sys.exit(f'{f}: row group {g} has {size} bytes, {r.num_rows} rows, the limit is {lim["group"]} (seed {SEED})')
        if lim['rg_rows'] is not None:
            if r.num_rows>lim['rg_rows']: sys.exit(f'{f}: row group {g} has {r.num_rows} rows, the limit is {lim["rg_rows"]} (seed {SEED})')
            if r.num_rows<lim['rg_rows']: under+=1
            if size*2>=lim['group']: byte_hit=True
        for c in cs:
            at=c.dictionary_page_offset or c.data_page_offset; end=at+c.total_compressed_size; flat='list' not in c.path_in_schema
            while at<end:
                at,h=header(b,at); at+=h[3]
                if h[1]==2:
                    if h[2]>lim['dict']: sys.exit(f'{f}: a dictionary of {c.path_in_schema} has {h[2]} bytes, the limit is {lim["dict"]} (seed {SEED})')
                    seen['dicts']+=1; continue
                n=h[5][1]; seen['pages']+=1
                # A page ends with the value that reaches the limit. Levels, and the lengths and blocks of differences, come on top.
                if h[2]>lim['page']+n//2+400 and n>1: sys.exit(f'{f}: a page of {c.path_in_schema} has {h[2]} bytes, {n} values, the limit is {lim["page"]} (seed {SEED})')
                if flat and n>lim['rows']: sys.exit(f'{f}: a page of {c.path_in_schema} has {n} rows, the limit is {lim["rows"]} (seed {SEED})')
    if lim['rg_rows'] is not None and not byte_hit and len(b)<128*1024*1024 and under>1:
        sys.exit(f'{f}: {under} of {m.num_row_groups} row groups are under row-group limit {lim["rg_rows"]} without hitting byte limit {lim["group"]} (seed {SEED})')
seen=dict(groups=0,pages=0,dicts=0)
for k in range(TABLES):
    n=rnd.choice([1,150,30000,300000,600000]); v=rnd.choice([2,3])
    rg_choices=[None,1000,7500,50_000,400_000] if n<=30000 else [None,25_000,150_000,400_000,800_000]
    rg_lim=rnd.choice(rg_choices); rg_sz=rnd.choice(rg_choices)
    if k==0 and rg_lim is None and rg_sz is None: rg_lim=400_000
    rg_rows=min(x for x in (rg_lim,rg_sz) if x is not None) if (rg_lim is not None or rg_sz is not None) else None
    lim=dict(group=rnd.choice([1000,200_000,3_000_000,134_217_728]),page=rnd.choice([1,1000,50_000,1_048_576]) if n<=30000 else rnd.choice([5000,50_000,1_048_576,8_000_000]),rows=rnd.choice([50,1000,20_000,1_000_000]),dict=rnd.choice([100,10_000,2_097_152,33_554_432]),plain=rnd.random()<.3,rg_rows=rg_rows)
    if n>30000: lim['group']=max(lim['group'],200_000)
    if rg_rows is not None and rnd.random()<.5: lim['group']=134_217_728
    del_rg=rnd.choice([None,200,5000])
    dels=dict(lim,group=rnd.choice([2000,1_000_000]),rows=rnd.choice([200,7000]),rg_rows=del_rg if del_rg is not None else rg_rows)
    props={'row-group-size-bytes':lim['group'],'page-size-bytes':lim['page'],'page-row-limit':lim['rows'],'dict-size-bytes':lim['dict'],'row-group-size-track-uncompressed':str(lim['plain']).lower()}
    if rg_lim is not None: props['row-group-limit']=rg_lim
    if rg_sz is not None: props['row-group-size']=rg_sz
    codec=rnd.choice([None,'zstd','snappy','none'])
    if codec: props['compression-codec']=codec
    del_props=[f"'write.delete.parquet.row-group-size-bytes' = '{dels['group']}'",f"'write.delete.parquet.page-row-limit' = '{dels['rows']}'"]
    if del_rg is not None: del_props.append(f"'write.delete.parquet.{rnd.choice(['row-group-limit','row-group-size'])}' = '{del_rg}'")
    ps=', '.join([f"'write.parquet.{a}' = '{b}'" for a,b in props.items()]+del_props+[f"'format-version' = '{v}'"])
    src=f'{W}/src.parquet'; con.execute(f"CREATE OR REPLACE TABLE T AS SELECT {COLS} FROM (SELECT i, (hash(i + {k}) >> 2)::BIGINT AS h FROM range({n}) t(i))"); con.execute(f"COPY T TO '{src}'")
    part=rnd.choice(['',' PARTITIONED BY (p)']); order=rnd.choice(['',' ORDER BY words',' ORDER BY few, id'])
    ice(f"CREATE TABLE t{k}{part} WITH ({ps}) AS SELECT * FROM '{src}'{order}")
    def check(what):
        for f in glob.glob(f'{W}/t{k}/data/**/*.parquet',recursive=True):
            names=pq.ParquetFile(f).schema_arrow.names; look(f,dels if 'file_path' in names else lim,seen)
            if pq.read_table(f,partitioning=None).num_rows!=con.execute(f"SELECT count(*) FROM (SELECT * FROM '{f}')").fetchone()[0]: sys.exit(f'{f}: PyArrow and DuckDB differ')
        meta=max(glob.glob(f'{W}/t{k}/metadata/*.metadata.json'),key=os.path.getmtime)
        theirs=StaticTable.from_metadata(meta).scan().to_arrow() if v==2 else None
        ice(f"COPY (SELECT * FROM t{k}) TO '{W}/mine.parquet' (OVERWRITE)")
        for who,rel in [('iceblood',f"'{W}/mine.parquet'")]+([('PyIceberg','theirs')] if theirs is not None else []):
            bad=con.execute(f"SELECT count(*) FROM ((SELECT * FROM T EXCEPT ALL SELECT * FROM {rel}) UNION ALL (SELECT * FROM {rel} EXCEPT ALL SELECT * FROM T))").fetchone()[0]
            if bad: sys.exit(f'{bad} rows of t{k} differ in {who} after {what} (seed {SEED}, {n} rows, {ps}{part}{order})')
    check('CREATE TABLE AS')
    for say in [f'DELETE FROM {{}} WHERE few % 3 = 1',f"UPDATE {{}} SET words = 'new ' || id WHERE few < 100"]: con.execute(say.format('T')); ice(say.format(f't{k}'))
    check('changes'); ice(f"CALL rewrite_data_files('t{k}', options => map('rewrite-all', 'true'))"); check('compaction')
    ice(f'DROP TABLE t{k}'); shutil.rmtree(f'{W}/t{k}',ignore_errors=True)
# Explicit check for dictionaries above 65,536 entries when write.parquet.dict-size-bytes is set.
src_big=f'{W}/big_dict.parquet'
con.execute(f"""COPY (
    SELECT ((i * 2654435761) % 80000)::BIGINT AS k,
           (((i * 2654435761) % 80000) / 100.0)::DECIMAL(7,2) AS amt,
           'key_' || ((i * 2654435761) % 80000)::VARCHAR || '_payload_padding' AS s,
           {{'x': 'nested_' || ((i * 2654435761) % 80000)::VARCHAR}} AS st
    FROM range(300000) t(i)
) TO '{src_big}'""")
ice(f"""CREATE TABLE big_dict WITH (
    'write.parquet.row-group-limit' = '300000',
    'write.parquet.dict-size-bytes' = '33554432',
    'iceblood.parquet.delta-encodings' = 'false'
) AS SELECT * FROM '{src_big}'""")
big_files=glob.glob(f'{W}/big_dict/data/**/*.parquet',recursive=True)
assert len(big_files)==1, big_files
bdata=open(big_files[0],'rb').read(); bm=pq.ParquetFile(big_files[0]).metadata
assert bm.num_row_groups==1 and bm.row_group(0).num_rows==300000
dict_counts={}
for ci in range(bm.row_group(0).num_columns):
    col=bm.row_group(0).column(ci)
    if col.dictionary_page_offset is not None:
        _,h=header(bdata,col.dictionary_page_offset)
        if h[1]==2: dict_counts[col.path_in_schema]=h[7][1]
for col_name in ('k','amt','s','st.x'):
    if dict_counts.get(col_name,0)<=65536: sys.exit(f'big_dict {col_name} expected >65536 dict entries, got {dict_counts}')
ice(f"COPY (SELECT * FROM big_dict) TO '{W}/big_dict_back.parquet' (OVERWRITE)")
bad=con.execute(f"SELECT count(*) FROM ((SELECT * FROM '{src_big}' EXCEPT ALL SELECT * FROM '{W}/big_dict_back.parquet') UNION ALL (SELECT * FROM '{W}/big_dict_back.parquet' EXCEPT ALL SELECT * FROM '{src_big}'))").fetchone()[0]
if bad: sys.exit(f'big_dict round-trip differed by {bad} rows')
ice('DROP TABLE big_dict')
shutil.rmtree(W); print(f"{TABLES} tables, {seen['groups']} row groups, {seen['pages']} pages and {seen['dicts']} dictionaries within their limits, all rows right")
