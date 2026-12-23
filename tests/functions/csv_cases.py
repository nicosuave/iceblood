# csv_cases.py BINARY DUCKDB [REGEX]: every CSV file in DuckDB's repository, and every call of read_csv in its tests, read by iceblood and by DuckDB.
# DUCKDB is a checkout of it. REGEX picks calls.
import sys,os,re,glob,collections
from concurrent.futures import ThreadPoolExecutor
from two_readers import Ours,duck
B,D=sys.argv[1],sys.argv[2]; ONLY=sys.argv[3] if len(sys.argv)>3 else ''
os.chdir(D)
def calls_in(s): # the calls with their brackets
    for m in re.finditer(r"\b(read_csv(_auto)?|sniff_csv)\s*\(",s,re.I):
        i,deep,quote=m.end(),1,False
        while i<len(s) and deep:
            if s[i]=="'": quote=not quote
            elif not quote: deep+={'(':1,')':-1}.get(s[i],0)
            i+=1
        if not deep: yield re.sub(r'\s*\n\s*',' ',s[m.start():i])
files=sorted(f for f in glob.glob('data/csv/**/*',recursive=True) if re.search(r'\.(csv|tsv|dat|txt)(\.gz|\.zst)?$',f))
calls=[f"'{f}'" if re.search(r'\.[ct]sv(\.gz|\.zst)?$',f) else f"read_csv('{f}')" for f in files]
for f in sorted(glob.glob('test/sql/copy/csv/**/*.test*',recursive=True)):
    s=open(f,errors='replace').read()
    for c in calls_in(s):
        c=c.replace('{DATA_DIR}','data').replace('__WORKING_DIRECTORY__','.')
        if '{' in re.sub(r"\{\s*'?\"?[\w ]+'?\"?\s*:",'',c) or '<' in c or '$' in c or '__TEST' in c or '://' in c or re.search(r'store_rejects|rejects_',c,re.I): continue
        if re.search(r"'data/",c): calls.append(c)
calls=[c for c in dict.fromkeys(calls) if re.search(ONLY,c)]
ours=Ours(B,D).read
# Whole numbers and decimals of ours have no smaller types, and the largest numbers stay text.
def plain(t): return re.sub(r'\b(INTEGER|SMALLINT|TINYINT|UTINYINT|USMALLINT|UINTEGER|UBIGINT)\b','BIGINT',t.replace('"NULL"','VARCHAR').replace('"','').replace('HUGEINT','DECIMAL(38,0)').replace('BIGNUM','VARCHAR').replace('FLOAT','DOUBLE'))
# DuckDB goes over the user's own arguments in no order.
def sniffed(r):
    if isinstance(r,str) or 'Prompt' not in r[0]: return r
    return r[0],r[1],[[' '.join(sorted(re.split(r',\s*|\(|\);',v))) if n in('UserArguments','Prompt') else v for n,v in zip(r[0],row)] for row in r[2]]
# Calls whose answers differ on purpose, or that wait for something else.
KNOWN=[(r'timestamp_tz\.csv.*TIMESTAMPTZ.*timestampformat','the format is used for times with a zone too'),
    (r'buffer_size','rows have to fit in the buffer there, and some faults depend on where one ends'),
    (r"unterminated_quote_escape\.csv'$",'a file with nothing but three quotes'),
    (r'timestamp_with_tz\.csv|ubn\*|ubn\[(12|23)\]|ubn\[!1-2\]','times with the name of a zone stay text'),
    (r'normalize_names_6','letters with another form, such as m²'),
    (r'unionbyname_21248','DuckDB says that the file has commas and gives it the columns of another dialect'),
    (r'STRUCT_PACK\(\)|main\.list_value','SQL that we do not take'),
    (r'invalid_utf_header','DuckDB takes the names from the first good row and reads it as a row too'),
    (r'crawl/d/\*\*/','a pattern that ends with a slash'),
    (r'14166/matching_types','DuckDB loses the only row of the second file'),
    (r'STRUCT\(','text is not cast to a struct'),
    (r"'DECIMAL\(18,15\)'",'decimals as candidates'),
    (r'headers/(un)?escaped_quote','DuckDB does not double the quotes in the names of its prompt'),
    (r'max_line_size = 1152921504606846976','a limit that is too large for DuckDB'),
    (r"'float'",'FLOAT is a DOUBLE here')]
def known(c): return next((why for r,why in KNOWN if re.search(r,c)),None)
n=collections.Counter()
with ThreadPoolExecutor(3) as ex:
    for c,o in zip(calls,ex.map(ours,calls)):
        o,d=sniffed(o),sniffed(duck(c))
        if isinstance(o,str) and isinstance(d,str): n['fail in both']+=1; continue
        if not isinstance(o,str) and not isinstance(d,str) and o[0]==d[0] and o[2]==d[2] and (not o[1] or list(map(plain,o[1]))==list(map(plain,d[1]))): n['same']+=1; continue
        if why:=known(c): n['known']+=1; continue
        n['bad']+=1; print('BAD',c,flush=True)
        if isinstance(o,str) or isinstance(d,str): print('   ours',o if isinstance(o,str) else ('ok',o[:2],o[2][:2]),'\n   duck',d if isinstance(d,str) else ('ok',d[:2],d[2][:2]))
        elif o[0]!=d[0] or list(map(plain,o[1]))!=list(map(plain,d[1])): print('   ours',str(o[:2])[:600],'\n   duck',str(d[:2])[:600])
        else:
            a,b=collections.Counter(map(tuple,o[2])),collections.Counter(map(tuple,d[2])); print('   rows',len(o[2]),len(d[2]),'only ours',str(list((a-b))[:2])[:500],'only duck',str(list((b-a))[:2])[:500])
print('calls',len(calls),dict(n))
sys.exit(1 if n['bad'] else 0)
