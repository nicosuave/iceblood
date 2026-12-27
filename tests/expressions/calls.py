"""calls.py BINARY [REGEX]: nanoseconds per row for functions of text, JSON and times and for casts, iceblood against DuckDB, those
furthest behind first. Best of 3 and of 2 runs on a warm local file of 10M generated rows, 4 threads each. Most values are
different, so that functions run once per row and not once per dictionary entry."""
import os, re, subprocess, sys, tempfile, time
import duckdb

BINARY, ONLY = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ''
ROWS = 10_000_000
FILE = os.path.join(tempfile.gettempdir(), 'iceblood-calls.parquet')
con = duckdb.connect()
con.execute("set threads=4; set timezone='UTC'")
if not os.path.exists(FILE):
    con.execute("""copy (select i, (hash(i)%100000)::int k,
 'user-'||(hash(i,1)%3000000)||'@Example.com' email,
 '/shop/Item-'||(hash(i,2)%5000000)||'/view/'||(hash(i,3)%50)||'?ref='||(hash(i,4)%1000) path,
 concat_ws(',', 'red','a'||(hash(i,5)%1000),'big','x'||(hash(i,6)%1000000)) tags,
 (hash(i,7)%10000000)::varchar num, ((hash(i,8)%100000000)/100.0)::decimal(18,2)::varchar price,
 strftime(timestamp '2024-01-01'+to_microseconds((hash(i,9)%31536000000000)::bigint),'%Y-%m-%d %H:%M:%S.%f') ts_text,
 strftime(date '2024-01-01'+(hash(i,10)%365)::int,'%d/%m/%Y') day_text,
 (timestamp '2024-01-01'+to_microseconds((hash(i,11)%31536000000000)::bigint)) ts,
 (timestamp '2024-01-01'+to_microseconds((hash(i,11)%31536000000000)::bigint))::timestamptz tz,
 '{"id": '||(hash(i,12)%10000000)||', "kind": "k'||(hash(i,13)%20)||'", "price": '||((hash(i,14)%100000)/100.0)||', "tags": ["a", "b'||(hash(i,15)%1000)||'", "c"], "who": {"name": "n'||(hash(i,16)%1000000)||'", "age": '||(hash(i,17)%90)||'}, "ok": true}' doc
 from range(ROWS) t(i)) to 'FILE' (format parquet)""".replace('ROWS', str(ROWS)).replace('FILE', FILE))

S = lambda x:f"select sum(strlen({x})) from T"
C = lambda x:f"select count({x}) from T"
QUERIES = {
'scan email':S('email'),'scan path':S('path'),'scan doc':S('doc'),'scan ts_text':S('ts_text'),
'->> early':S("doc->>'kind'"),'->> int':S("doc->>'id'"),'->> nested':S("doc->'who'->>'name'"),'json_extract obj':S("json_extract(doc,'$.who')"),
'json_extract list paths':C("json_extract_string(doc,['$.id','$.kind','$.price'])[3]"),
'(->>)::int':"select sum((doc->>'id')::bigint) from T",'(->>)::double':"select sum((doc->>'price')::double) from T",
'json to struct':"select sum(json_transform(doc,'{\"id\":\"BIGINT\",\"kind\":\"VARCHAR\",\"price\":\"DOUBLE\"}').price) from T",
'json to list':"select sum(len((doc->'tags')::varchar[])) from T",
'from_json':"select sum(from_json(doc,'{\"id\":\"BIGINT\",\"who\":{\"age\":\"INT\"}}').who.age) from T",
'json_array_length':"select sum(json_array_length(doc,'$.tags')) from T",
'json_object':S("json_object('k',k,'e',email)::varchar"),
'split_part':S("split_part(path,'/',3)"),'split len':"select sum(len(string_split(tags,','))) from T",'split [2]':S("string_split(tags,',')[2]"),
'unnest split':"select count(*),min(x) from (select unnest(string_split(tags,',')) x from T)",
'concat ||':S("email||'-'||num"),'concat()':S("concat(email,'-',num,k)"),'concat_ws':S("concat_ws('|',email,num,price)"),
'substring':S("substring(path,3,12)"),'left':S("left(email,8)"),'right':S("right(email,8)"),
'upper':S("upper(email)"),'lower':S("lower(email)"),'replace':S("replace(path,'/','::')"),'trim':S("trim(email)"),'reverse':S("reverse(email)"),'lpad':S("lpad(num,12,'0')"),
'position':"select sum(position('view' in path)) from T",'starts_with':"select count(*) from T where starts_with(path,'/shop/Item-12')",
'strptime':"select max(strptime(ts_text,'%Y-%m-%d %H:%M:%S.%f')) from T",'strptime day':"select max(strptime(day_text,'%d/%m/%Y')) from T",
'try_strptime':"select max(try_strptime(day_text,['%Y-%m-%d','%d/%m/%Y'])) from T",
'strftime':S("strftime(ts,'%Y-%m-%d %H:%M')"),'strftime long':S("strftime(ts,'%a, %d %b %Y %H:%M:%S')"),
'trunc tz':"select max(date_trunc('day',tz at time zone 'America/New_York')) from T",'trunc tz back':"select max(date_trunc('hour',tz at time zone 'America/New_York') at time zone 'America/New_York') from T",
"text::int":"select sum(num::int) from T","text::double":"select sum(price::double) from T","text::decimal":"select sum(price::decimal(18,2)) from T",
"text::timestamp":"select max(ts_text::timestamp) from T","text::date":"select max(ts_text::date) from T","try_cast":"select count(try_cast(email as int)) from T",
"int::text":S("k::varchar"),"ts::text":S("ts::varchar"),"double::text":S("(k/7)::varchar"),"decimal::text":S("(k/100.0)::decimal(18,2)::varchar"),
'md5':S("md5(email)"),'sha256':S("sha256(email)"),'hash':"select count(hash(email)) , max(hash(email)>0) from T",
'regexp_extract':S("regexp_extract(path,'ref=([0-9]+)',1)"),'regexp_replace g':S("regexp_replace(path,'[0-9]+','N','g')"),'regexp_split':"select sum(len(regexp_split_to_array(tags,','))) from T",
'extract_all':"select sum(len(regexp_extract_all(path,'[0-9]+'))) from T",
'case like':"select count(case when email like '%99%' then 1 end) from T",'url_decode':S("url_decode(path)"),'to_json':S("to_json(email)::varchar"),
'format':S("format('{}-{}',email,k)"),'printf':S("printf('%s-%d',email,k)"),'chr/ascii':"select sum(ascii(email)) from T",'levenshtein':"select sum(levenshtein(num,price)) from T",
'epoch_ms':"select sum(epoch_ms(ts)) from T",'dayname':S("dayname(ts)"),
'<<':"select max(1::bigint<<(k%60)::int) from T",'>>':"select sum(i>>3) from T",'century':"select sum(century(ts)) from T",'len int::text':"select sum(length(i::varchar)) from T",
'int||int':S("i||'-'||k"),'surrogate key':S("md5(concat_ws('|',i,k,ts))"),'list_avg':"select sum(list_avg([i,k])) from T",'list_product':"select sum(list_product([i,k])) from T",
'list_position':"select sum(list_position([i,k,7],7)) from T",'bit_or by':"select max(b) from (select k%100,bit_or(i) b from T group by 1)",'json_valid':"select count(*) from T where json_valid(doc)",
'cbrt':"select sum(cbrt(i)) from T",'atan':"select sum(atan(i::double)) from T",'asin':"select sum(asin(k/200000)) from T",
'hex int':S("to_hex(i)"),'bin int':S("to_binary(k)"),'hex text':S("hex(email)"),'unhex':"select sum(octet_length(unhex(hex(num)))) from T",'to_base64':S("to_base64(email::blob)"),
'format_bytes':S("format_bytes(i*1000)"),'chr':S("chr((k%90+33)::int)"),'chr wide':S("chr((k%50000+33)::int)"),'monthname':S("monthname(ts)"),'to_base':S("to_base(i,7)"),
'translate':S("translate(email,'abc-','xyz_')"),'trim chars':S("trim(email,'umo')"),'repeat':S("repeat(num,3)"),'rpad':S("rpad(num,12,'0')"),
'url_encode':S("url_encode(path)"),'strip_accents':S("strip_accents(email)"),'initcap parts':S("upper(left(email,1))||lower(substring(email,2))"),
'length':"select sum(length(email)) from T",'contains':"select count(*) from T where contains(path,'view/7')",'ends_with':"select count(*) from T where ends_with(email,'7@Example.com')",
'ilike':"select count(*) from T where email ilike '%99@example%'",'regexp_matches':"select count(*) from T where regexp_matches(path,'Item-[0-9]*7/')",
'parse_filename':S("parse_filename(path)"),'jaro_winkler':"select sum(jaro_winkler_similarity(num,price)) from T",'damerau':"select sum(damerau_levenshtein(num,price)) from T",
'text <':"select count(*) from T where num<price",'text max':"select max(email) from T",'nullif':S("nullif(num,price)"),'coalesce':S("coalesce(nullif(num,'5'),price)"),
'date::text':S("ts::date::varchar"),'time::text':S("ts::time::varchar"),'interval::text':S("(to_seconds(k))::varchar"),'bool::text':S("(k>50)::varchar"),'bigint::text':S("(i*1000003)::varchar"),
'strftime date':S("strftime(ts::date,'%d/%m/%Y')"),'ts::date':"select max(ts::date) from T",'extract year':"select sum(year(ts)) from T",'extract week':"select sum(week(ts)) from T",
'extract dow':"select sum(dayofweek(ts)) from T",'trunc month':"select max(date_trunc('month',ts)) from T",'trunc week':"select max(date_trunc('week',ts)) from T",
'date_diff month':"select sum(date_diff('month',ts,timestamp '2025-03-01')) from T",'date + months':"select max(ts+to_months(k%12)) from T",'make_date':"select max(make_date(2000+k%20,k%12+1,k%28+1)) from T",
'epoch':"select sum(epoch(ts)) from T",'age':"select max(age(timestamp '2025-03-01',ts)) from T",'last_day':"select max(last_day(ts)) from T",
'round':"select sum(round(k/7,2)) from T",'round decimal':"select sum(round((k/100.0)::decimal(18,2),1)) from T",'ln':"select sum(ln(k+1)) from T",'exp':"select sum(exp(k/100000)) from T",
'sin':"select sum(sin(k)) from T",'pow':"select sum(pow(k,1.5)) from T",'sqrt':"select sum(sqrt(k)) from T",'atan2':"select sum(atan2(k,i)) from T",'gcd':"select sum(gcd(k,360)) from T",'bit_count':"select sum(bit_count(i)) from T",
'int // %':"select sum(i//(k+1)+i%(k+1)) from T",'double::int':"select sum((k/7)::int) from T",
'list literal':"select sum(len([k,i,5])) from T",'list_sort':"select sum(list_sort([k,i,5])[1]) from T",'list_contains':"select count(*) from T where list_contains([k,i,5],7)",
'list_transform':"select sum(list_sum(list_transform([k,i,5],lambda x:x+1))) from T",'list_filter':"select sum(len(list_filter([k,i,5],lambda x:x>50))) from T",'range':"select sum(len(range(k%10))) from T",
'list_distinct':"select sum(len(list_distinct([k,i,5]))) from T",'array_to_string':S("array_to_string(string_split(tags,','),';')"),'list slice':"select sum(len(string_split(tags,',')[2:3])) from T",
}

out = []
for name, q in QUERIES.items():
    if not re.search(ONLY, name): continue
    q = re.sub(r'\bT\b', f"'{FILE}'", q)
    r = subprocess.run([BINARY, '--no-init', '--workers', '4', '--repeat', '3', q], capture_output=True, text=True)
    ours = [int(t) / 1e6 for t in re.findall(r'time_us=(\d+)', r.stdout + r.stderr)]
    if not ours:
        print(f'{name:24} failed: {r.stderr[:120]}')
        continue
    theirs = []
    for _ in range(2):
        t = time.time()
        con.execute(q).fetchall()
        theirs.append(time.time() - t)
    out.append((min(ours) / min(theirs), name, min(ours), min(theirs)))
print(f"{'call':24} {'iceblood':>8} {'DuckDB':>7} {'ratio':>5}  (ns per row)")
for ratio, name, a, b in sorted(out, reverse=True): print(f'{name:24} {a / ROWS * 1e9:8.1f} {b / ROWS * 1e9:7.1f} {ratio:5.2f}')
