"""blooms.py ICEBLOOD SEED FILES: the Bloom filters that iceblood writes, for COPY, by a table's properties and by its indexes. Random columns of every type
with few and many values and nulls. Values that are there are looked up in the filters by DuckDB and by the format's rules, written out here,
so none may be missing, and values that aren't, of which few may pass. iceblood's own answers to such lookups are compared too."""
import datetime,os,random,shutil,struct,subprocess,sys,tempfile
import duckdb,xxhash
ICE,SEED,FILES=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3])
rnd=random.Random(SEED); W=tempfile.mkdtemp(prefix='blooms-'); con=duckdb.connect()
TYPES={'i':('INTEGER','(h % {n})::INTEGER * 7 - 50'),'l':('BIGINT','(h % {n})::BIGINT * 99999999977 - 5'),'s':('VARCHAR',"'v' || (h % {n})"),'d':('DATE',"DATE '2020-01-01' + (h % {n} % 9000)::INTEGER"),
       't':('TIMESTAMP',"TIMESTAMP '2020-01-01' + INTERVAL (h % {n}) SECOND"),'f':('DOUBLE','(h % {n})::DOUBLE / 4 - 10'),'r':('REAL','((h % {n}) % 60000)::REAL / 4 - 10'),'m':('DECIMAL(9,2)','((h % {n}) % 60000)::DECIMAL(9,2) / 4'),
       'g':('DECIMAL(18,3)','((h % {n}) / 8)::DECIMAL(18,3)'),'w':('DECIMAL(30,2)','((h % {n}) / 4)::DECIMAL(30,2) - 7'),'u':('UUID',"md5((h % {n})::VARCHAR)::UUID"),'b':('BLOB',"encode('b' || (h % {n}))")}
def ice(sql,folder=W):
    r=subprocess.run([ICE,'--no-init','--folder',folder,sql],capture_output=True,text=True)
    if r.returncode: sys.exit(f'{sql}\n{r.stderr}')
    return [l for l in r.stdout.splitlines() if not l.startswith('time_us')]
def files_of(path): return [f'{d}/{f}' for d,_,fs in os.walk(path) for f in fs if f.endswith('.parquet')] if os.path.isdir(path) else [path]
SALTS=[0x47b6137b,0x44974d91,0x8824ad5b,0xa2b7289d,0x705495c7,0x2df1424b,0x9efc4947,0x5c6bfb31]
def lets_through(bits,h):
    at=((h>>32)*(len(bits)//32)>>32)*32
    return all(struct.unpack_from('<I',bits,at+4*i)[0]>>((h*SALTS[i]&0xffffffff)>>27)&1 for i in range(8))
def plain(c,v):
    """A value as a Parquet page has it."""
    if c in 'im': return struct.pack('<i',v if c=='i' else int(v*100))
    if c in 'lg': return struct.pack('<q',v if c=='l' else int(v*1000))
    if c=='d': return struct.pack('<i',(v-datetime.date(1970,1,1)).days)
    if c=='t': return struct.pack('<q',(v-datetime.datetime(1970,1,1))//datetime.timedelta(microseconds=1))
    if c in 'fr': return struct.pack('<d' if c=='f' else '<f',v)
    return v.encode() if c=='s' else v.bytes if c=='u' else bytes(v) if c=='b' else int(v.scaleb(2)).to_bytes(13,'big',signed=True)
made=0; asked,passed=({c:0 for c in TYPES} for _ in range(2))
for k in range(FILES):
    n=rnd.choice([1,3,50,2000,40000,200000]); rows=rnd.choice([10,3000,60000,300000]); share=rnd.choice([.1,.01,.01,.001]); null=rnd.choice([0,0,7])
    cols=', '.join(f"{'CASE WHEN i % 7 <> 0 THEN ' if null else ''}({e.format(n=n)})::{t}{' END' if null else ''} AS {c}" for c,(t,e) in TYPES.items())
    src=f'{W}/src.parquet'; con.execute(f"COPY (SELECT {cols} FROM (SELECT i, hash(i + {k}) h FROM range({rows}) t(i))) TO '{src}' (WRITE_BLOOM_FILTER false)")
    table=rnd.random()<.6; out=f'{W}/t{k}' if table else f'{W}/o{k}.parquet'
    if table:
        props=', '.join(f"'write.parquet.bloom-filter-enabled.column.{c}'='true', 'write.parquet.bloom-filter-fpp.column.{c}'='{share}'" for c in TYPES); most="'write.parquet.bloom-filter-max-bytes'='4000000'"
        if rnd.random()<.5: ice(f"CREATE TABLE t{k} WITH ({props}, {most}) AS SELECT * FROM '{src}'")
        else:
            # CREATE INDEX asks for the same, and the properties say only how large the filters are.
            sizes=', '.join(p for p in props.split(', ') if '-fpp.' in p); ice(f"CREATE TABLE t{k} WITH ({sizes}, {most}) AS FROM '{src}' WITH NO DATA; CREATE INDEX some ON t{k} (i, l, s, d, t, f); CREATE INDEX others ON t{k} USING art (r, m, g, w, u, b); INSERT INTO t{k} FROM '{src}'")
    else: ice(f"COPY (SELECT * FROM '{src}') TO '{out}' (BLOOM_FILTER_FALSE_POSITIVE_RATIO {share})")
    con.execute(f"CREATE OR REPLACE TABLE T AS FROM '{src}'")
    for f in files_of(out):
        groups=con.execute(f"SELECT count(DISTINCT row_group_id) FROM parquet_metadata('{f}')").fetchone()[0]
        # Groups of the same file differ in length, as several workers cut them.
        con.execute(f"CREATE OR REPLACE TEMP TABLE of_group AS SELECT row_group_id grp, sum(n) OVER (ORDER BY row_group_id) - n AS from_row, sum(n) OVER (ORDER BY row_group_id) AS to_row FROM (SELECT DISTINCT row_group_id, row_group_num_rows n FROM parquet_metadata('{f}'))")
        have={c:(n,size) for c,n,size in con.execute(f"SELECT path_in_schema, count(bloom_filter_offset), sum(bloom_filter_length) FROM parquet_metadata('{f}') GROUP BY 1").fetchall()}; made+=sum(n for n,_ in have.values())
        if table and any(have[c][0]!=groups for c in TYPES if con.execute(f'SELECT count({c}) FROM T').fetchone()[0]): sys.exit(f'filters are missing in {f}: {have} of {groups} (seed {SEED})')
        for c,(t,e) in TYPES.items():
            if not have[c][0]: continue
            there=con.execute(f"SELECT DISTINCT {c}::VARCHAR FROM '{f}' WHERE {c} IS NOT NULL USING SAMPLE 40 ROWS").fetchall()
            for (v,) in there:
                lit=f"'{v}'::{t}"; left=con.execute(f"SELECT count(*) FROM parquet_bloom_probe('{f}', '{c}', {lit}) WHERE NOT bloom_filter_excludes").fetchone()[0]
                real=con.execute(f"SELECT count(DISTINCT grp) FROM read_parquet('{f}', file_row_number=true), of_group WHERE file_row_number >= from_row AND file_row_number < to_row AND {c} = {lit}").fetchone()[0]
                if left<real: sys.exit(f'{c} = {v} is in {real} row groups of {f}, but {left} filters let it through (seed {SEED})')
            data=open(f,'rb').read()
            for g,at,size in con.execute(f"SELECT row_group_id, bloom_filter_offset, bloom_filter_length FROM parquet_metadata('{f}') WHERE path_in_schema = '{c}' AND bloom_filter_offset IS NOT NULL").fetchall():
                bits=data[at+size-(size-15)//32*32:at+size]
                for (v,) in con.execute(f"SELECT DISTINCT {c} FROM (FROM read_parquet('{f}', file_row_number=true) WHERE file_row_number >= (SELECT from_row FROM of_group WHERE grp = {g}) AND file_row_number < (SELECT to_row FROM of_group WHERE grp = {g})) WHERE {c} IS NOT NULL LIMIT 2000").fetchall():
                    if not lets_through(bits,xxhash.xxh64_intdigest(plain(c,v))): sys.exit(f'{c} = {v} is missing from the filter of row group {g} of {f} (seed {SEED})')
                asked[c]+=2000*share; passed[c]+=sum(lets_through(bits,rnd.getrandbits(64)) for _ in range(2000))
    name=f't{k}' if table else f"'{out}'"
    for c,(t,e) in TYPES.items():
        v=con.execute(f'SELECT {c}::VARCHAR FROM T WHERE {c} IS NOT NULL LIMIT 1 OFFSET {rnd.randrange(rows//2+1)}').fetchone()
        if v and t not in ('BLOB','UUID','REAL'):
            q=f"SELECT count(*) FROM {{}} WHERE {c} = '{v[0]}'::{t}"; got,want=ice(q.format(name))[1],str(con.execute(q.format('T')).fetchone()[0])
            if got!=want: sys.exit(f'{q.format(name)}: {got}, not {want} (seed {SEED})')
    shutil.rmtree(out,ignore_errors=True)
shutil.rmtree(W); print(f'{made} filters, no value missing; absent values passed, and how many were expected:',', '.join(f'{c} {passed[c]} of {asked[c]:.0f}' for c in asked))
