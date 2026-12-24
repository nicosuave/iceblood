"""The table that speed.py and json_bytes.py read: 1.5 million made-up events with a log message and a JSON document each."""
import os, tempfile, duckdb

EVENTS = os.path.join(tempfile.gettempdir(), 'iceblood-events.parquet')


def make():
    if os.path.exists(EVENTS): return EVENTS
    con = duckdb.connect()
    con.execute("SET threads=4; SET timezone='UTC'")
    con.execute(f"""COPY (SELECT i AS id,
TIMESTAMP '2026-01-01' + to_microseconds((i*17231007)%(86400000000*300)) AS ts,
(TIMESTAMP '2026-01-01' + to_microseconds((i*17231007)%(86400000000*300)))::TIMESTAMPTZ AS tz,
CASE WHEN i%50=0 THEN NULL ELSE ['Error','Warning','Info','Debug','Payment Declined','Card Verified','Login Failed'][1+(hash(i)%7)::INT] || ' while handling request ' || md5(i::VARCHAR) || ' from Host-' || (hash(i+1)%5000) || CASE WHEN hash(i+2)%100=0 THEN ' Timeout exceeded' WHEN hash(i+2)%100=1 THEN ' connection Refused' ELSE ' completed in ' || (hash(i+3)%900) || ' ms' END END AS msg,
['Mozilla/5.0 (iPhone; CPU iPhone OS ','Mozilla/5.0 (Linux; Android ','Mozilla/5.0 (Windows NT ','curl/'][1+(hash(i+9)%4)::INT] || (hash(i+10)%500) || ') AppleWebKit' AS ua,
json_object('event',['view','click','buy','signup'][1+(hash(i+4)%4)::INT],'user',json_object('id',hash(i+5)%100000,'country',['US','DE','FR','JP'][1+(hash(i+6)%4)::INT],'email',md5((i+7)::VARCHAR)||'@Example.com'),'props',json_object('a',i%97,'b',md5((i+8)::VARCHAR),'c',md5((i+9)::VARCHAR)||md5((i+10)::VARCHAR),'tags',['x','y',(i%13)::VARCHAR]),'amount',(hash(i+11)%100000)/100.0,'ok',i%3=0,'session',md5((i//20)::VARCHAR))::VARCHAR AS js
FROM range(1500000) t(i)) TO '{EVENTS}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 125000)""")
    return EVENTS
