# speed.py BINARY [REGEX] [FILE]: seconds for one function over 3 million texts, iceblood against DuckDB, 4 threads each, best of 3. FILE has other expressions to time, one a line.
import subprocess,sys,os,tempfile,glob,time,shutil,re,duckdb,pyarrow as pa,pyarrow.parquet as pq,random
B=sys.argv[1]; only=sys.argv[2] if len(sys.argv)>2 else ''
w=os.path.join(tempfile.gettempdir(),'iceblood-functions')+'/big'
if not os.path.exists(w+'/t/metadata/version-hint.text'):
    from pyiceberg.catalog.sql import SqlCatalog
    os.makedirs(w); con=duckdb.connect()
    con.execute("select setseed(0.5)")
    a=con.execute("""select i as id, md5(i::varchar)||' '||left(md5((i*7)::varchar),(random()*20)::int)||', '||(i%1000) as s, 'name '||(hash(i)%5000) as t, (random()*20)::int as n, random()*100 as d,
      timestamp '1990-01-01'+to_microseconds((random()*1e15)::bigint) as ts, date '1990-01-01'+(random()*10000)::int as day, (random()*1e9)::bigint as w from range(3000000) r(i)""").to_arrow_table()
    cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
    ice=cat.create_table('m.t',a.schema,location=f'file://{w}/t'); ice.append(a)
    md=ice.metadata_location.replace('file://',''); shutil.copy(md,f'{w}/t/metadata/v1.metadata.json'); open(f'{w}/t/metadata/version-hint.text','w').write('1')
con=duckdb.connect(); con.execute("set threads=4"); con.execute(f"create view t as from read_parquet('{w}/t/data/*.parquet')")
Q=[] if len(sys.argv)>3 else ["max(bit_count(id::bigint::bit))","sum(bit_position('101'::bit,id::bigint::bit))","length(bitstring_agg(n::int,0,20)::varchar)","length(lttb(id,d,1000 order by id))","count(s)","max(left(s,n::int))","max(right(s,5))","max(reverse(s))","max(lpad(s,70,'*'))","max(split_part(s,' ',2))","max(split_part(s,',',-1))","sum(strpos(s,'99'))","max(translate(s,'abc','xyz'))","max(trim(s,'0123456789'))","max(repeat(t,2))","max(concat_ws('-',t,s,id))","sum(levenshtein(s,'d41d8cd98f00b204e9800998ecf8427e'))","sum(levenshtein(t,'name 1234'))","max(jaro_winkler_similarity(s,'d41d8cd98f00b204e9800998ecf8427e'))","max(md5(s))","max(sha256(s))","max(hex(w))","max(to_base64(encode(s)))","max(chr((n+65)::int))","sum(ascii(s))","max(upper(s))","max(left(t,3))","sum(damerau_levenshtein(t,'name 1234'))","max(format_bytes(w))","max(url_encode(s))","sum(jaccard(s,'abc123'))","max(hash(s))","max(hash(id,w))","max(format('{} {:05d} {:.2f}',t,n,d))","max(printf('%.3f %d',d,w))","max(strip_accents(s))","max(nfc_normalize(s||'é'))","sum(switch(n,map {1:5,2:6,3:7},0))","count(random())","count(uuid())"]
Q+=[l.strip() for l in open(sys.argv[3])] if len(sys.argv)>3 else []
for e in Q:
    if only and not re.search(only,e): continue
    q=f"select {e} from t"; o=re.sub(r'::int\b','',e)
    a=b=9e9
    for _ in range(3):
        t=time.time(); r=subprocess.run([B,'--workers','4','--folder',w,f"select {o} from t"],capture_output=True,text=True); a=min(a,time.time()-t)
        t=time.time(); x=con.execute(q).fetchall(); b=min(b,time.time()-t)
    y=(r.stdout.strip().split('\n') or [''])[-1]
    same='' if y.strip('"')==str(x[0][0]) else f'  ours {y[:60]} duck {str(x[0][0])[:60]} {r.stderr[:80]}'
    print(f"{e:62} {a:6.2f} {b:6.2f} {a/b:5.2f}{same}",flush=True)
