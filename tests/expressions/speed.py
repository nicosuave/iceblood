# speed.py BINARY [REGEX]: milliseconds for expressions over text, JSON and times, iceblood against DuckDB, 4 threads each, best of 4 on a warm local file.
import duckdb, re, subprocess, sys, time
from events import make

BINARY, ONLY = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ''
FILE = make()
QUERIES = {
    'decode msg (sum length)': 'select sum(strlen(msg)) from T',
    "LIKE '%refused%'": "select count(*) from T where msg like '%Refused%'",
    "ILIKE '%refused%'": "select count(*) from T where msg ilike '%refused%'",
    'lower() LIKE': "select count(*) from T where lower(msg) like '%refused%'",
    'lower(coalesce()) LIKE': "select count(*) from T where lower(coalesce(msg,'')) like '%refused%'",
    're literal alt': "select count(*) from T where regexp_matches(msg,'(Refused|exceeded|aborted)')",
    're alt over lower(coalesce())': "select count(*) from T where regexp_matches(lower(coalesce(msg,'')),'(refused|exceeded|aborted)')",
    're alt (?i)': "select count(*) from T where regexp_matches(msg,'(refused|exceeded|aborted)','i')",
    '5 re over lower(coalesce())': "select count(*) filter (where regexp_matches(lower(coalesce(msg,'')),'refused|reset')),count(*) filter (where regexp_matches(lower(coalesce(msg,'')),'declin(e|ed)')),count(*) filter (where regexp_matches(lower(coalesce(msg,'')),'login.*fail|failed')),count(*) filter (where regexp_matches(lower(coalesce(msg,'')),'time ?out')),count(*) filter (where regexp_matches(lower(coalesce(msg,'')),'host-4[0-9]{3}')) from T",
    're class': "select count(*) from T where regexp_matches(msg,'Host-4[0-9]{3} completed in [0-9]{2} ms')",
    're_extract group': "select count(distinct regexp_extract(msg,'Host-([0-9]+)',1)) from T",
    're_replace digits': "select max(regexp_replace(msg,'[0-9]+','N','g')) from T",
    're on dictionary ua': "select regexp_extract(ua,'(iPhone|Android|Windows)',1) k,count(*) from T group by 1 order by 1",
    'decode js': 'select sum(strlen(js)) from T',
    'js 1 path early': "select js->>'event' k,count(*) from T group by 1 order by 1",
    'js 1 path late': "select count(distinct js->>'session') from T",
    'js 1 nested': "select js->'user'->>'country' k,count(*) from T group by 1 order by 1",
    'js 6 paths': "select js->>'event' k,js->'user'->>'country' c,sum((js->>'amount')::double),max(js->>'session'),count(*) filter (where js->>'ok'='true'),max(js->'props'->>'b') from T group by 1,2 order by 1,2",
    'js missing key': "select count(js->>'nope') from T",
    'js filter eq': "select count(*) from T where js->>'event'='click' and js->'user'->>'country'='US'",
    'js lower email like': "select count(*) from T where lower(js->'user'->>'email') like '%ab12%'",
    'date_trunc day ts': "select date_trunc('day',ts) d,count(*) from T group by 1 order by 1 limit 5",
    'hour ts': 'select extract(hour from ts) d,count(*) from T group by 1 order by 1 limit 5',
    'year+month ts': 'select sum(year(ts)*month(ts)) from T',
    'AT TIME ZONE trunc day': "select date_trunc('day',tz at time zone 'America/New_York') d,count(*) from T group by 1 order by 1 limit 5",
    'strftime': "select strftime(ts,'%Y-%m-%d') d,count(*) from T group by 1 order by 1 limit 5",
    'strftime minute': "select count(distinct strftime(ts,'%Y-%m-%d %H:%M')) from T",
    'case chain': "select case when lower(msg) like '%declined%' then 'd' when lower(msg) like '%failed%' then 'f' when lower(msg) like '%verified%' then 'v' else 'o' end k,count(*) from T group by 1 order by 1",
    'json 1 key present': "select count(js->>'event') from T",
    'json 2': "select count(js->>'event'),count(js->>'session') from T",
    'json 3': "select count(js->>'event'),count(js->>'session'),count(js->>'amount') from T",
    'json 6': "select count(js->>'event'),count(js->>'session'),count(js->>'amount'),count(js->>'ok'),count(js->'user'->>'id'),count(js->'props'->>'b') from T",
    'json 6 via extract list': "select count(x[1]),count(x[6]) from (select json_extract_string(js,['$.event','$.session','$.amount','$.ok','$.user.id','$.props.b']) x from T)",
    'json cast struct': 'select count(json_transform(js,\'{"event":"VARCHAR","session":"VARCHAR","amount":"DOUBLE"}\').session) from T',
    'json_valid': 'select count(*) from T where json_valid(js)',
    'path $.user.country': "select count(json_extract_string(js,'$.user.country')) from T",
    'amount to double': "select sum((js->>'amount')::double) from T",
    'text distinct lower': 'select count(distinct lower(ua)) from T',
    'sum(strlen(lower(msg)))': 'select sum(strlen(lower(msg))) from T',
    'tz hour': "select extract(hour from tz at time zone 'America/New_York') h,count(*) from T group by 1 order by 1",
    'time_bucket': "select time_bucket(interval '15 minutes',ts) h,count(*) from T group by 1 order by 1 limit 3",
    'strptime': "select count(strptime(strftime(ts,'%Y-%m-%d %H:%M:%S'),'%Y-%m-%d %H:%M:%S')) from T",
}
PATTERNS = ['refused|reset', 'declin(e|ed)', 'login.*fail|failed', 'time ?out', 'host-4[0-9]{3}', '(refused|exceeded|aborted)', '[0-9]+ ms$', 'warn.*[0-9]{3} ms', '^(info|debug)', 'error|fatal|panic|exception|timeout|refused|reset|denied']
for p in PATTERNS: QUERIES['(?i) ' + p] = f"select count(*) from T where regexp_matches(msg,'{p}','i')"
for p in PATTERNS: QUERIES['lower() ' + p] = f"select count(*) from T where regexp_matches(lower(msg),'{p}')"

con = duckdb.connect()
con.execute("SET threads=4; SET timezone='UTC'")
con.execute(f"CREATE VIEW T AS FROM '{FILE}'")
print(f"{'query':62} {'iceblood':>8} {'DuckDB':>7} {'ratio':>5}")
for name, q in QUERIES.items():
    if ONLY and not re.search(ONLY, name): continue
    r = subprocess.run([BINARY, '--no-init', '--workers', '4', '--repeat', '4', re.sub(r'\bT\b', f'"{FILE}"', q)], capture_output=True, text=True)
    times = [int(t) / 1000 for t in re.findall(r'time_us=(\d+)', r.stderr)]
    if not times:
        print(f'{name:62} failed: {r.stderr[:120]}')
        continue
    best = 1e9
    for _ in range(4):
        t = time.time()
        con.execute(q).fetchall()
        best = min(best, (time.time() - t) * 1000)
    print(f'{name:62} {min(times):8.0f} {best:7.0f} {min(times) / best:5.2f}', flush=True)
