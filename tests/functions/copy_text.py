# copy_text.py BINARY [REGEX]: COPY .. TO for CSV and JSON by iceblood and DuckDB. Both have to fail at the same statements and to leave
# the same files with the same bytes, once unpacked. Rows come from a file in Parquet, and from the statements themselves.
import duckdb,os,sys,re,subprocess,shutil,tempfile,gzip,zstandard
from concurrent.futures import ThreadPoolExecutor
B=sys.argv[1]; only=sys.argv[2] if len(sys.argv)>2 else ''
w=tempfile.mkdtemp(prefix='iceblood-copy-text-')
duckdb.sql("""copy (select i as id, (i%3)::int as g, case i%7 when 0 then null when 1 then '' when 2 then 'a,b' when 3 then 'say "x"' when 4 then 'line'||chr(10)||'break' when 5 then '#c; |\\' else 'plain é' end as s,
  i*1.25 as f, (i/8)::double as d, (i*1.01)::decimal(18,3) as dc, i%2=0 as b, date '2020-01-01'+i::int as day, timestamp '2020-01-01 01:02:03.45'+to_hours(i) as ts, timestamptz '2020-01-01 01:02:03+00'+to_hours(i) as tz, time '10:00:00'+to_minutes(i) as tm,
  ('00000000-0000-4000-8000-'||lpad(i::varchar,12,'0'))::uuid as u, 'ab\\x00c'::blob as bl, [i,null,3] as l, ['a,b','c"d',null] as lt, {'x':i,'y':'q"r','z':[date '2020-02-03']} as st, map{'k':i} as m, null::int as n, case when i%5=0 then null else 'infinity'::double end as inf, '{"a": [1, 2]}'::json as j
  from range(40) r(i)) to '{w}/t.parquet'""".replace('{w}',w))
duckdb.sql("copy (select i as id, 'name '||(i%1000) as name, i*0.5 as v, date '2020-01-01'+(i%900)::int as day from range(400000) r(i)) to '{w}/big.parquet'".replace('{w}',w))
ONE="select 1 a, 'x,y' b, null c"; TWO="select 1 a, 2 b union all select 3,4 order by a"; NONE='select 1 a, 2 b where false'; TXT="select 'x\"y' a, 'a\\b' b, null c, '' d, 'a|b' e, 'it''s, ok' f, 'NA' g, '#h' h"
# Parts of a list or a struct have no format here.
F="select * exclude(st) from '{w}/t.parquet' order by id"; T="from '{w}/t.parquet' order by id"; TIME="select date '2020-01-02' a, timestamp '2020-01-02 03:04:05.6' b, timestamptz '2020-01-02 03:04:05+00' c"
Q=[f"copy ({ONE}) to '{{d}}/{n}'" for n in ['a.csv','a','a.tsv','a.txt','a.json','a.jsonl','a.ndjson','a.csv.gz','a.json.zst','a.json.gz','a.gz','a.CSV','a.csv.zst']]
Q+=[f"copy ({ONE}) to '{{d}}/a' ({o})" for o in ['format csv','format json','format csv, partition_by a','format csv, partition_by (a), header false','format json, partition_by a','format json, partition_by a, array','format csv, partition_by a, compression gzip','format json, partition_by a, compression zstd',
  'format csv, partition_by a, write_partition_columns','format json, partition_by a, write_partition_columns',"format json, partition_by a, filename_pattern 'x{i}', file_extension 'y'",'format json, per_thread_output','format csv, per_thread_output','format csv, partition_by (a,b,c)','format bogus','format csv, partition_by zz','format json, compression gzip','format csv, compression none']]
Q+=[f"copy ({q}) to '{{d}}/a.{f}' ({o})" for q in [ONE,TWO,NONE,TXT] for f,o in [('csv','header false'),('csv','header'),('csv',"header 'no'"),('csv','force_quote *'),('csv','force_quote (a,b)'),('csv','force_quote b'),('csv','force_quote (zz)'),('csv',"delim '|'"),('csv',"sep ';'"),('csv',"delim '\\t'"),('csv',"delimiter '||'"),
  ('csv',"quote ''''"),('csv',"quote ''"),('csv',"escape ''"),('csv',"escape '\\'"),('csv',"quote '|', escape '|'"),('csv',"comment ''"),('csv',"comment ';'"),('csv',"nullstr 'NA'"),('csv',"null '\\N'"),('csv',"nullstr ''"),('csv',"new_line '\\r\\n'"),('csv',"new_line 'zz'"),('csv',"header false, prefix '<', suffix '>'"),('csv',"prefix '<', suffix '>'"),('csv',"prefix '<', header false"),
  ('csv',"header true, prefix '<', suffix '>'"),('csv',"delim '\"'"),('csv',"quote ','"),('csv',"nullstr ','"),('csv',"nullstr '\"'"),('csv','skip 1'),('csv','bogus 1'),('csv',"compression gzip"),('csv',"compression snappy"),('csv',"compression zstd, header false, prefix '<', suffix '>'"),('csv','array'),('json','array'),('json','array false'),('json','array, compression gzip'),('json',"delim ','"),('json','header'),('json','compression zstd')]]
Q+=[f"copy ({F if 'format ' in o else T}) to '{{d}}/a.{f}'{o}" for f,o in [('csv',''),('json',''),('json',' (array)'),('csv'," (dateformat '%d/%m/%Y', timestampformat '%Y, %H:%M')"),('csv',' (timestampformat iso)'),('json'," (dateformat '%d/%m/%Y')"),('json'," (timestampformat '%Y \"%H:%M\"')"),('csv'," (force_quote *, nullstr '-')"),('csv.gz',''),('json.zst',''),('csv'," (delim '-')"),('csv'," (delim '0', header false)")]]
Q+=[f"copy ({TIME}) to '{{d}}/a.{f}' ({o})" for f in('csv','json') for o in ["dateformat '%d/%m/%Y'","timestampformat '%d/%m/%Y %H'","date_format '%y', timestamp_format '%s'"]]+[f"copy ({TIME}) to '{{d}}/a.csv' (timestampformat iso)"]
Q+=["copy (select 1 a, 2 a, 3 a) to '{d}/a.csv'","copy (select 1 a, 2 a, 3 a) to '{d}/a.json'","copy (select 1 as \"a,b\", 2 as \"q\"\"r\") to '{d}/a.csv'","copy (select 1 as \"a,b\", 2 as \"q\"\"r\") to '{d}/a.json'","copy (select 17014118346046923173168730371588410572::decimal(38,0) as h, 1e300 as r, 0.1::float as f, -5 as n) to '{d}/a.csv'",
 "copy (select 17014118346046923173168730371588410572::decimal(38,0) as h, 1e300 as r, -5 as n) to '{d}/a.json'","copy (from '{w}/big.parquet' order by id) to '{d}/a.csv'","copy (from '{w}/big.parquet' order by id) to '{d}/a.json'","copy (from '{w}/big.parquet' order by id) to '{d}/a.json' (array)","copy (from '{w}/big.parquet' order by id) to '{d}/a.csv.gz'",
 "copy (from '{w}/big.parquet' order by id) to '{d}/a.json.gz' (array)","copy (select * replace(id%3 as id) from '{w}/big.parquet' order by v) to '{d}/p' (format csv, partition_by id)","copy (select * replace(id%3 as id) from '{w}/big.parquet' order by v) to '{d}/p' (format json, partition_by id)","copy '{w}/t.parquet' to '{d}/a.csv'"]
def files(d):
    out={}
    for p,_,fs in os.walk(d):
        for f in fs:
            b=open(os.path.join(p,f),'rb').read()
            if b[:2]==b'\x1f\x8b': b=b'gzip '+gzip.decompress(b)
            elif b[:4]==b'\x28\xb5\x2f\xfd': b=b'zstd '+b''.join(iter(lambda r=zstandard.ZstdDecompressor().stream_reader(__import__('io').BytesIO(b),read_across_frames=True):r.read(1<<24),b''))
            out[os.path.relpath(os.path.join(p,f),d)]=b
    return out
def ours(k):
    d=f'{w}/o{k}'; os.makedirs(d); r=subprocess.run([B,Q[k].replace('{d}',d).replace('{w}',w)],capture_output=True,text=True); return (r.stderr[:200] if r.returncode else None),files(d)
ks=[k for k in range(len(Q)) if re.search(only,Q[k])]; same=both=bad=0
with ThreadPoolExecutor(4) as ex: got=dict(zip(ks,ex.map(ours,ks)))
for k in ks:
    d=f'{w}/d{k}'; os.makedirs(d); e=None
    try: duckdb.sql(Q[k].replace('{d}',d).replace('{w}',w))
    except Exception as x: e=str(x)[:200]
    f=files(d); oe,of=got[k]
    if e and oe: both+=1; continue
    # Files of a worker each hold rows of a different one, and rows of a partition may come in any order.
    if not e and not oe and (of==f or 'big' in Q[k] and 'partition_by' in Q[k] and {n:sorted(b.split(b'\n')) for n,b in f.items()}=={n:sorted(b.split(b'\n')) for n,b in of.items()}): same+=1; continue
    bad+=1; print('BAD',Q[k]); print('   ours',oe or {n:b[:150] for n,b in of.items()}); print('   duck',e or {n:b[:150] for n,b in f.items()})
    for n in f:
        if n in of and len(f[n])>150 and f[n]!=of[n]:
            i=next((i for i in range(min(len(f[n]),len(of[n]))) if f[n][i]!=of[n][i]),-1); print('   at',i,of[n][max(i-40,0):i+60],f[n][max(i-40,0):i+60])
print(len(ks),'statements:',same,'the same files,',both,'fail in both,',bad,'bad'); shutil.rmtree(w); sys.exit(bad>0)
