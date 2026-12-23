# json_speed.py BINARY [REGEX]: seconds for JSON functions over 300,000 documents of about 300 bytes, iceblood against DuckDB, 4 threads each, best of 3. Both read the same Parquet file.
import subprocess,sys,os,tempfile,time,shutil,re,duckdb
B=sys.argv[1]; only=sys.argv[2] if len(sys.argv)>2 else ''
w=os.path.join(tempfile.gettempdir(),'iceblood-functions')+'/json'
if not os.path.exists(w+'/t/metadata/version-hint.text'):
    from pyiceberg.catalog.sql import SqlCatalog
    os.makedirs(w,exist_ok=True); con=duckdb.connect()
    a=con.execute("""select i as id, format('{{"id":{},"type":"{}","actor":{{"id":{},"login":"user-{}","tags":["a{}","b",{}]}},"repo":{{"name":"org/{}","stars":{}}},"public":{},"payload":{{"size":{},"ratio":{:.4f},"commits":[{{"sha":"{}","message":"fix \\"{}\\" now"}},{{"sha":"{}","message":"more"}}]}},"at":"{}"}}',
      i, ['PushEvent','WatchEvent','ForkEvent','IssuesEvent'][1+(hash(i)%4)::int], hash(i*3)%100000, hash(i*3)%100000, i%7, i%13, hash(i*5)%5000, hash(i*5)%900, i%3=0, i%50, (hash(i)%100000)::double/7000.0, md5(i::varchar), i%100, md5((i+1)::varchar), timestamp '2024-01-01'+to_seconds(i)) as j,
      format('{{"size":{},"repo":{{"stars":null,"x":{}}}}}', i%9, i%5) as p, 'n'||(i%50) as s, i%50 as n from range(300000) r(i)""").to_arrow_table()
    cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
    ice=cat.create_table('m.t',a.schema,location=f'file://{w}/t'); ice.append(a)
    md=ice.metadata_location.replace('file://',''); shutil.copy(md,f'{w}/t/metadata/v1.metadata.json'); open(f'{w}/t/metadata/version-hint.text','w').write('1')
con=duckdb.connect(); con.execute("set threads=4"); con.execute(f"create view t as from read_parquet('{w}/t/data/*.parquet')")
Q=["max(j||'')","max(j->>'$.type')","sum((j->>'$.actor.id')::bigint)","sum((j->'$.payload.ratio')::double)","max(j->>'$.at')","max(j->>'id'), max(j->>'type'), max(j->'repo'->>'name'), max(j->'payload'->>'size')",
 "max(j->'$.payload.commits[1].sha')","max(j->>'/repo/name')","max((j->'$.payload.commits[*].message')[1])","count(*) filter (where json_exists(j,'$.public'))","max(json_type(j,'$.payload'))","sum(json_array_length(j,'$.payload.commits'))","max(json_keys(j)[1])",
 "count(*) filter (where json_valid(j))","max(j::json)","max(json(j))","max(json_structure(j))","max(json_pretty(j))","max(json_normalize(j))","max(json_merge_patch(j,p))","max(json_set(j,'$.repo.stars','5'::json))","max(json_remove(j,'$.actor'))","count(*) filter (where json_contains(j,'{\"public\":true}'))",
 "max(json_object('id',id,'s',s,'n',[n,1]))","max(to_json({'a':id,'b':s}))","max(json_array(id,s,n))","max(from_json(j,'{\"id\":\"BIGINT\",\"type\":\"VARCHAR\",\"actor\":{\"login\":\"VARCHAR\"}}').type)"]
W=["select max(length(x)) from (select n, json_group_array(s) x from t group by n)","select max(length(x)) from (select n, json_group_object(id,s) x from t group by n)","select json_group_structure(j) from t","select count(*), max(e.key) from t, json_each(j) e","select count(*), max(e.fullkey) from t, json_tree(j) e",
 "select j->>'$.type', count(*) from t group by 1 order by 2, 1","select count(*) from t where j->>'$.type' = 'PushEvent' and (j->>'$.payload.size')::int > 40"]
for q in ['select '+e+' from t' for e in Q]+W:
    if only and not re.search(only,q): continue
    a=b=9e9
    for _ in range(3):
        t=time.time(); r=subprocess.run([B,'--warehouse',w,q],capture_output=True,text=True); a=min(a,time.time()-t)
        if a>8: break
    for _ in range(3): t=time.time(); x=con.execute(q).fetchall(); b=min(b,time.time()-t)
    y=(r.stdout.strip().split('\n') or [''])[-1].replace('"','')
    same='' if y==','.join(str(v) for v in x[-1]).replace('"','') else f'  ours {y[:60]} duck {str(x[-1])[:60]} {r.stderr[:80]}'
    print(f"{q[:100]:100} {a:6.2f} {b:6.2f} {a/b:5.2f}{same}",flush=True)
