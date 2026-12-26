"""C: a name, the SQL type, and its smallest and largest value as SQL, for each type of DuckDB's test_all_types()."""
import duckdb

c = duckdb.connect()
c.execute("set timezone = 'UTC'")
D='🦆'*6
nul="NULL"
arr="[42, 999, NULL, NULL, -42]"; varr=f"['{D}', 'goose', NULL, '']"
s0="{'a': NULL::INTEGER, 'b': NULL::VARCHAR}"; s1=f"{{'a': 42, 'b': '{D}'}}"
f0="[NULL, 2, 3]"; f1="[4, 5, 6]"; v0="['a', NULL, 'c']"; v1="['d', 'e', 'f']"
C=[]
def t(name,typ,a,b,quote=True):
    q=(lambda x:"'"+x+"'") if quote else (lambda x:x)
    C.append((name,typ,q(a),q(b)))
t('bool','BOOLEAN','false','true',False)
for n,ty,lo,hi in [('tinyint','TINYINT',-2**7,2**7-1),('smallint','SMALLINT',-2**15,2**15-1),('int','INTEGER',-2**31,2**31-1),('bigint','BIGINT',-2**63,2**63-1),('hugeint','HUGEINT',-2**127,2**127-1),('uhugeint','UHUGEINT',0,2**128-1),('utinyint','UTINYINT',0,255),('usmallint','USMALLINT',0,65535),('uint','UINTEGER',0,2**32-1),('ubigint','UBIGINT',0,2**64-1)]: t(n,ty,str(lo),str(hi))
row=c.execute("select bignum::varchar from test_all_types()").fetchall()
t('bignum','BIGNUM',row[0][0],row[1][0])
for n,ty,a,b in [('date','DATE','5877642-06-25 (BC)','5881580-07-10'),('time','TIME','00:00:00','24:00:00'),('timestamp','TIMESTAMP','290309-12-22 (BC) 00:00:00','294247-01-10 04:00:54.775806'),
 ('timestamp_s','TIMESTAMP_S','290309-12-22 (BC) 00:00:00','294247-01-10 04:00:54'),('timestamp_ms','TIMESTAMP_MS','290309-12-22 (BC) 00:00:00','294247-01-10 04:00:54.775'),('timestamp_ns','TIMESTAMP_NS','1677-09-22 00:00:00','2262-04-11 23:47:16.854775806'),
 ('time_tz','TIMETZ','00:00:00+15:59:59','24:00:00-15:59:59'),('timestamp_tz','TIMESTAMPTZ','290309-12-22 (BC) 00:00:00+00','294247-01-10 04:00:54.775806+00'),('timestamp_tz_ns','TIMESTAMPTZ_NS','1677-09-22 00:00:00+00','2262-04-11 23:47:16.854775806+00'),
 ('float','FLOAT','-3.4028234663852886e+38','3.4028234663852886e+38'),('double','DOUBLE','-1.7976931348623157e+308','1.7976931348623157e+308'),
 ('dec_4_1','DECIMAL(4,1)','-999.9','999.9'),('dec_9_4','DECIMAL(9,4)','-99999.9999','99999.9999'),('dec_18_6','DECIMAL(18,6)','-999999999999.999999','999999999999.999999'),('dec38_10','DECIMAL(38,10)','-'+'9'*28+'.'+'9'*10,'9'*28+'.'+'9'*10),
 ('uuid','UUID','00000000-0000-0000-0000-000000000000','ffffffff-ffff-ffff-ffff-ffffffffffff'),('interval','INTERVAL','00:00:00','83 years 3 months 999 days 00:16:39.999999')]: t(n,ty,a,b)
t('varchar','VARCHAR',f"'{D}'","'goo' || chr(0) || 'se'",False)
t('blob','BLOB',r'thisisalongblob\x00withnullbytes',r'\x00\x00\x00a')
t('bit','BIT','0010001001011100010101011010111','10101')
t('small_enum',"ENUM('DUCK_DUCK_ENUM', 'GOOSE')",'DUCK_DUCK_ENUM','GOOSE')
t('medium_enum',"ENUM("+", ".join(f"'enum_{i}'" for i in range(300))+")",'enum_0','enum_299')
t('large_enum',"ENUM('enum_0', 'enum_69999')",'enum_0','enum_69999')
def e(n,ty,a,b): t(n,ty,a,b,False)
e('int_array','INTEGER[]','[]',arr)
e('double_array','DOUBLE[]','[]',"['42', 'nan', 'inf', '-inf', NULL, '-42']")
e('date_array','DATE[]','[]',"['1970-01-01', 'infinity', '-infinity', NULL, '2022-05-12']")
e('timestamp_array','TIMESTAMP[]','[]',"['1970-01-01', 'infinity', '-infinity', NULL, '2022-05-12 16:23:45']")
e('timestamptz_array','TIMESTAMPTZ[]','[]',"['1970-01-01 00:00:00+00', 'infinity', '-infinity', NULL, '2022-05-12 23:23:45+00']")
e('varchar_array','VARCHAR[]','[]',varr)
e('nested_int_array','INTEGER[][]','[]',f"[[], {arr}, NULL, [], {arr}]")
S='STRUCT(a INTEGER, b VARCHAR)'
e('struct',S,s0,s1)
e('struct_of_arrays','STRUCT(a INTEGER[], b VARCHAR[])',"{'a': NULL, 'b': NULL}",f"{{'a': {arr}, 'b': {varr}}}")
e('array_of_structs',S+'[]','[]',f"[{s0}, {s1}, NULL]")
e('map','MAP(VARCHAR, VARCHAR)','MAP {}',f"MAP {{'key1': '{D}', 'key2': 'goose'}}")
e('union','UNION("name" VARCHAR, age SMALLINT)',"union_value(\"name\" := 'Frank')","union_value(age := 5::SMALLINT)")
e('fixed_int_array','INTEGER[3]',f0,f1); e('fixed_varchar_array','VARCHAR[3]',v0,v1)
e('fixed_nested_int_array','INTEGER[3][3]',f"[{f0}, NULL, {f0}]",f"[{f1}, {f0}, {f1}]")
e('fixed_nested_varchar_array','VARCHAR[3][3]',f"[{v0}, NULL, {v0}]",f"[{v1}, {v0}, {v1}]")
e('fixed_struct_array',S+'[3]',f"[{s0}, {s1}, {s0}]",f"[{s1}, {s0}, {s1}]")
e('struct_of_fixed_array','STRUCT(a INTEGER[3], b VARCHAR[3])',f"{{'a': {f0}, 'b': {v0}}}",f"{{'a': {f1}, 'b': {v1}}}")
e('fixed_array_of_int_list','INTEGER[][3]',f"[[], {arr}, []]",f"[{arr}, [], {arr}]")
e('list_of_fixed_int_array','INTEGER[3][]',f"[{f0}, {f1}, {f0}]",f"[{f1}, {f0}, {f1}]")
t('time_ns','TIME_NS','00:00:00','24:00:00')
g=c.execute("select geometry::varchar from test_all_types()").fetchall()
t('geometry','GEOMETRY',g[0][0],g[1][0])
