# list.py BINARY: brings docs/functions-list.md and pkg/engine/function_names.blood, which Tab completion offers, up to date: which of DuckDB's functions iceblood has, asking it for each name.
import duckdb,subprocess,sys,os,tempfile,re,json
from concurrent.futures import ThreadPoolExecutor
B=sys.argv[1]; con=duckdb.connect(); LAKE=os.path.join(tempfile.gettempdir(),'iceblood-functions')+'/lake'; HERE=os.path.dirname(os.path.abspath(__file__))
SKIP=re.compile(r'^(pg_|has_|col_description|obj_description|shobj_description|inet_|format_pg_type|format_type|icu_|current_(catalogs|role|user|connection|transaction|query|schemas?|database|setting|catalog)|in_search_path|query$|query_table|which_secret|write_log|getvariable|get_block|session_user|user$|txid|nextval|currval|add_parquet_key|parse_duckdb_log|__internal|finalize$|combine$|to_aggregate|aggregate_state|remap_struct|register_external|remove_grammar|setval|vertex_extract|create_sort_key|vector_type|stats$|alias$|constant_or_null|cast_to_type|can_cast|is_histogram|invalidate|variant_typeof|sleep_ms|nfc_normalize_|duck|pragma|test_|enable_|disable_|force_|storage|summary$|sniff|read_|parquet_|glob$|seq_scan|index_scan|repeat_row$|checkpoint|arrow_|pandas_|python_|query_table|json_execute|json_serialize|json_deserialize|from_substrait|get_(?!bit$)|collate_|IS |add_grammar|combine_aggr|create_external|deregister|destroy_ext|decimal_|hive_part|index_key|invoke$|make_type|replace_type|truncate_duckdb|map_to_pg|map_type_id|json_copy|variant_comp|variant_bytes|variant_norm|timetz_byte|bitstring_byte|.*_comma_default|sum_no_overflow)')
rows=con.execute("""select function_name, function_type, list(distinct alias_of) a from duckdb_functions() where function_type in ('scalar','aggregate','macro','table') and regexp_matches(function_name,'^[a-zA-Z_]') group by all""").fetchall()
collations=set(x[0] for x in con.execute("select collname from pragma_collations()").fetchall())
alias={};kinds={}
for n,k,a in rows:
    if SKIP.match(n) or n.lower() in collations or n.startswith('__'): continue
    kinds.setdefault(n,set()).add(k); al=[x for x in (a or []) if x]
    if al: alias[n]=al[0]
win=[r[0] for r in con.execute("select distinct function_name from duckdb_functions() where function_type='window'").fetchall()]
for n in win: kinds.setdefault(n,set()).add('window')
extra=['coalesce','nullif','cast','try_cast','extract','ifnull','if','greatest','least','unnest']
def has(n):
    for call in (f'{n}(1)',f'{n}([1])',f'{n}([1],1)',f'{n}([1],1,1)',f'{n}(1,1,1)',f'{n}(1) over ()',f'{n}()',n,f'* from {n}(null::varchar)'):
        r=subprocess.run([B,'--folder',LAKE,'select '+call],capture_output=True,text=True)
        if not re.search(r'there is no function|there is no table|no table function|there is no column|not a window function|no window function',r.stderr): return True
    return False
names=sorted(kinds)
with ThreadPoolExecutor(4) as ex: ok=dict(zip(names,ex.map(has,names)))
GROUPS=json.load(open(HERE+'/groups.json'))
def group(n):
    for g,p in GROUPS:
        if re.match(p,n): return g
    return 'Other'
out={}
for n in names: out.setdefault(group(n),([],[]))[0 if ok[n] else 1].append(n)
built=sum(ok.values()); doc=os.path.join(HERE,'..','..','docs','functions-list.md')
text=open(doc).read(); text=text[:text.index('### ')]
text=re.sub(r'\d+ of \d+ names',f'{built} of {len(names)} names',text)
for g,_ in GROUPS+[['Other','']]:
    if g not in out: continue
    a,b=out[g]; text+=f'### {g}\n\n'
    if a: text+='Built: '+', '.join(f'`{x}`' for x in a)+'.\n\n'
    if b: text+='Missing: '+', '.join(f'`{x}`' for x in b)+'.\n\n'
open(doc,'w').write(text.rstrip()+'\n'); print(built,'of',len(names))
with open(os.path.join(HERE,'..','..','pkg','engine','function_names.blood'),'w') as f:
    f.write('/// Written by tests/functions/list.py.\nnamespace engine\n\n/// DuckDB\'s functions that expressions can call here.\npriv const FUNCTION_NAMES: str = "'+' '.join(n for n in names if ok[n])+'"\n')
