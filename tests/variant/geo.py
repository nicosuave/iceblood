# geometry in SQL compared with DuckDB as text: geo.py BIN [SEED]
import sys,tempfile,subprocess,csv,io,duckdb,random,concurrent.futures as cf
c=duckdb.connect(); R=random.Random(int(sys.argv[2]) if len(sys.argv)>2 else 1)
def num(): return R.choice([str(R.randint(-9,9)),str(R.randint(-9,9)),repr(R.uniform(-180,180)),repr(R.uniform(-1,1)*10**R.randint(-25,25)),'1e16','0.00001','-0.0','1e21','1e15'])
def pl(d): return ' '.join(num() for _ in range(d))
def seq(f,lo=1): return '('+', '.join(f() for _ in range(R.randint(lo,4)))+')'
def body(k,d):
    if R.random()<.1 : return 'EMPTY'
    if k==0: return '('+pl(d)+')'
    if k==1: return seq(lambda:pl(d))
    if k==2: return seq(lambda:seq(lambda:pl(d)))
    if k==3: return seq(lambda:R.choice([pl(d),'('+pl(d)+')','EMPTY']))
    return seq(lambda:body(k-3,d))
N=['POINT','LINESTRING','POLYGON','MULTIPOINT','MULTILINESTRING','MULTIPOLYGON']
def wkt(z='',depth=0):
    d=2+len(z.strip()); k=R.randint(0,6 if depth<2 else 5)
    if k==6: return 'GEOMETRYCOLLECTION '+z+(seq(lambda:wkt(z,depth+1)) if R.random()>.1 else 'EMPTY')
    n=N[k]; n=R.choice([n,n.lower()]); return n+' '+z+body(k,d)
G=[wkt(R.choice(['','','','Z ','M ','ZM '])) for _ in range(60)]
P=['POINT '+z+'('+pl(2+len(z.strip()))+')' for z in ['','','Z ','M ','ZM ','','']]+['POINT EMPTY']
V="(values "+','.join(f"({i},'{g}'::geometry)" for i,g in enumerate(G))+",(99,null)) t(id,g)"
W="(values "+','.join(f"({i},'{g}'::geometry)" for i,g in enumerate(P))+",(99,null),(98,'POINT(1 2)'),(97,'POINT(1 2)'),(96,'LINESTRING(0 0,1 1)'),(95,'point(-1 5)')) t(id,g)"
Q=[l for l in f'''select id,g from @V
select id,st_astext(g),g::varchar from @V
select id,g::blob from @V
select id,g::blob::geometry from @V
select id,g::varchar::geometry from @V
select id,st_asgeojson(g) from @V
select id,st_geomfromgeojson(st_asgeojson(g)) from @V where id<99 and not st_asgeojson(g) like '%NaN%' and not (g::varchar like '%EMPTY%')
select id from @V order by g,id
select min(g),max(g),count(g),count(distinct g) from @V
select id,vertex_extract(g,'x'),vertex_extract(g,'Y'),vertex_extract(g,'z'),vertex_extract(g,'m') from @V
select id,vertex_extract(g,'x'),vertex_extract(g,'Y'),vertex_extract(g,'z'),vertex_extract(g,'m') from @W
select a.id,b.id from @Va, @Vb where a.g && b.g
select id, g && 'POLYGON((-5 -5,5 -5,5 5,-5 5,-5 -5))' from @V
select id, st_intersects_extent(g,'POINT(1 2)'::geometry) from @W
select g,count(*) from @W group by g order by g
select distinct g from @W order by g desc
select id from @W where g='POINT(1 2)'
select id from @W where g in ('POINT(1 2)','POINT EMPTY')
select id from @W where g<>'POINT(1 2)' and g is not null
select id,g<'POINT(1 2)',g>='POINT(1 2)',g is null,g is not distinct from 'POINT(1 2)'::geometry from @W
select a.id,b.id from @Wa join @Wb on a.g=b.g
select id,[g,g],{{'a':g,'b':id}},map{{id:g}} from @W
select id,[g]::varchar[] from @W
select [g][1],{{'a':g}}.a, {{'a':g}}['a'] from @W
select ['POINT(1 2)','POINT EMPTY']::geometry[]
select id from @W order by [g],id
select id from @W order by {{'g':g,'i':id}} desc
select min([g]),max([g]) from @W
select id,min(g) over (order by id),max(g) over (order by id), row_number() over (partition by g order by id) from @W order by id
select g||'x','x'||g from @W
select coalesce(g,'POINT(7 7)') from @W
select case when id>2 then g else 'POINT(7 7)'::geometry end from @W
select case when id>2 then g end from @W
select nullif(g,'POINT(1 2)') from @W
select greatest(g,'POINT(1 2)'::geometry),least(g,'POINT(1 2)'::geometry) from @W where g is not null
select g from @W union select 'POINT(1 2)'::geometry order by 1
select g from @W intersect select 'POINT(1 2)'::geometry
select st_crs(g),st_crs(st_setcrs(g,'EPSG:3857')) from @W
select st_crs('POINT(1 2)'::geometry('OGC:CRS84'))
select geometry 'POINT(1 2)'
select 'POINT(1 2)'::geometry('OGC:CRS84') = 'POINT(1 2)'::geometry
select 'SRID=4326; point z (1 2 3)'::geometry, ' POINTZM( 1 2 3 4 ) '::geometry, 'POINT(.5 1.)'::geometry
select st_geomfromwkb('\\x00\\x00\\x00\\x00\\x01\\x3F\\xF0\\x00\\x00\\x00\\x00\\x00\\x00\\x40\\x00\\x00\\x00\\x00\\x00\\x00\\x00'::blob)
select st_geomfromwkb('\\x01\\x01\\x00\\x00\\x20\\xE6\\x10\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\x00\\xF0?\\x00\\x00\\x00\\x00\\x00\\x00\\x00@'::blob)
select st_geomfromgeojson('{{"type":"MultiPoint","coordinates":[[1,2],[3,4,5]]}}'), st_geomfromgeojson('{{"coordinates":[],"type":"Point"}}'), st_geomfromgeojson('{{"type":"Polygon","coordinates":[[[0,0],[1,0],[1,1.5e3],[0,0]]]}}')
select st_geomfromgeojson('{{"type":"GeometryCollection","geometries":[{{"type":"Point","coordinates":[1,2]}},{{"type":"MultiPolygon","coordinates":[[[[0,0],[1,0],[1,1],[0,0]]]]}}]}}')
select any_value(g) from @W where id=98'''.split('\n')]
E=["select 'POINT(1)'::geometry","select 'POINT(1 2 3)'::geometry","select 'CIRCLE(1 2)'::geometry","select 'POLYGON(EMPTY)'::geometry","select 'POINT(1 2) x'::geometry","select 1::geometry","select 'POINT(1 2)'::geometry::int","select upper('POINT(1 2)'::geometry)","select 'POINT(1 2)'::geometry + 1","select 'POINT(1 2)'::geometry('OGC:CRS84')='POINT(1 2)'::geometry('OGC:CRS83')","select s::geometry from (values ('POINT(1 2)'),('x')) t(s)","select 'abc'::blob::geometry","select st_geomfromgeojson('{\"type\":\"Point\"}')","select st_geomfromgeojson('{')","select vertex_extract('POINT(1 2)'::geometry,'q')","select sum(g) from (select 'POINT(1 2)'::geometry g)","select [1]::geometry","select ['x']::geometry[]","select st_nothing(1)"]
def ask(q):
    r=subprocess.run([sys.argv[1],'--warehouse',tempfile.gettempdir(),q],env={},capture_output=True,text=True); return q,(r.stderr.strip()[:250] if r.returncode else list(csv.reader(io.StringIO(r.stdout,newline='')))[1:])
def fill(q):
    for k,v in (('@V',V),('@W',W)):
        q=q.replace(k+'a',v.replace(' t(',' a(')).replace(k+'b',v.replace(' t(',' b(')).replace(k,v)
    return q
def short(q): return q.replace(V,'@V').replace(W,'@W')[:200]
bad=0
with cf.ThreadPoolExecutor(3) as ex:
    for q,g in ex.map(ask,[fill(q) for q in Q]):
        try: w=[['NULL' if x is None else x for x in y] for y in c.execute(f'select columns(*)::varchar from ({q})').fetchall()]
        except Exception as e: w=str(e)[:200]
        if 'order by' not in q.lower() and isinstance(g,list) and isinstance(w,list): g=sorted(g); w=sorted(w)
        if g!=w: bad+=1; print('DIFF',short(q),'\n    ',g if isinstance(g,str) or isinstance(w,str) or len(g)!=len(w) else [(a,b) for x,y in zip(g,w) for a,b in zip(x,y) if a!=b][:4],'' if isinstance(w,list) and isinstance(g,list) and len(g)==len(w) else w)
    for q,g in ex.map(ask,E):
        try: c.execute(q).fetchall(); d='DUCKDB ACCEPTS'
        except Exception as e: d=''
        if not isinstance(g,str) or d: print('err',q,'->',g,d)
        elif len(sys.argv)>3: print('err',q,'->',g)
print(len(Q),bad,'different')
