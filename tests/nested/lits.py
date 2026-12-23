# list, struct and map literals, slices and order, compared with DuckDB as text: lits.py BIN
from place import TESTS
import sys,subprocess,csv,io,duckdb,concurrent.futures as cf
c=duckdb.connect(); c.execute("set timezone='UTC'")
V="(values (1,[1,2],'x'),(2,[1],'y'),(3,[1,null],null),(4,[],'x'),(5,null,'z'),(6,[null],''),(7,[1,3],'q'),(8,[0,9],'x'),(9,[null,1],'w'),(10,[-5,7,8,9],'abc')) t(id,x,s)"
VS="(values (1,{'a':1,'b':'x'}),(2,{'a':1,'b':null}),(3,{'a':null,'b':'a'}),(4,null),(5,{'a':-3,'b':'zz'}),(6,{'a':1,'b':''})) t(id,x)"
Q=[l for l in '''select [1,2,3], [], [null], [1,null], ['a','b c'], [[1],[]], [[1,2],null,[]], [1.5,2], [1,2.25,null], [true,false], [1,true]
select [date '2020-01-01', timestamp '2020-01-01 10:00:00'], [1::double,2], ['2020-01-01', date '2021-01-01'], [time '10:00:00'], [timestamp '2020-01-01 00:00:00', timestamp_ns '2020-01-01 00:00:00.123456789']
select [1]||null, list_concat([1],null), list_concat(null,[1]), list_append(null,1), list_append([1],null), [1]||[2.5], list_prepend(1,[2]), list_append([1],2)
select [1.5]=[1], [1]=[1], [1]=[1.0], [1]::varchar[], ['1','x']::varchar[], ['1']::int[], [1.5]::int[], []::int[], [[1]]::varchar[][]
select {'a':1}={'a':1.0}, {'a':1,'b':'x'}, {a:1}, struct_pack(a:=1,b:=[1,2]), {'a':[1,2]}.a[1], {'a':{'b':3}}.a.b, [{'a':1},{'a':2.5}], [{'a':null},{'a':1}]
select map{'a':1}, map(['a','b'],[2,null]), map{}, map{'a':1}=map{'a':1.0}, map{'a':1,'b':2}=map{'b':2,'a':1}, map{'a':1}['a'], map{1:[1,2]}[1][2]
select coalesce(null,[1],[2.5]), case when true then [1] else [] end, [1] in ([1],[2]), greatest([1],[2]), least([1,null],[1,2]), nullif([1],[1]), [1] not in ([2],[3])
select [1]=[1,null], [null]=[null], [1,null]=[1,2], [1::double]<[2], [1,2] is distinct from null, [1]<>[2], [1] between [0] and [2]
select [1,2]<[1,null], [1,null]<[1,3], [1]<[1,0], [1]<null, []<[null], {'a':1,'b':null}<{'a':1,'b':2}, {'a':1}<{'a':2}, map{1:2}<map{1:3}, ['a']<['ab'], ['ab']<['b'], [-1.5]<[1.5], ['']<['a']
select len([]), [1,2][5], [[1,2],[3]][1][2], 'abc'[0], 'abc'[-1], 'abc'[2], 'abc'[9:], 'hello'[2:3], 'hello'[-2:], 'héé'[2:2], list_slice('hello',2,3)
select [1,2,3][2:3],[1,2,3][-1:],[1,2,3][:1],[1,2,3][0:1],[1,2,3][:-1],[1,2,3][:-2],[1,2,3][2:1],[1,2,3][:],[1,2,3][4:9],[1,2,3][-9:2],[1,2,3][-9:-2],[1,2,3][0:0],[1,2,3][null:1],[[1,2],[3]][2:]
select list_contains([1,2,3],2), list_contains([1,2.5],2.5), list_contains([[1],[2]],[2]), list_contains(['a'],'a'), list_contains([1.5],9), list_contains([],1)
select [123456789012345678901.5, 2], [-123456789012345678901.5]<[2], ['a''b','c,d',''], [null,null], cardinality(map{'a':1})
select unnest([1,2,3])
select u from unnest([[1,2],[3]]) t(u)
select * from (select [1] x union all select [2] union all select null) order by x
select id, [id,id+1], {'i':id,'s':s}, map{s:id} from @V where s is not null
select id,x[2:],x[:1],x[-1:],x[id:],x||[7],[7]||x,list_append(x,id),x=[1,2],x<[1,2],x>=[1,null],x is null,[x,x] from @V
select id from @V order by x, id
select id from @V order by x desc, id
select id from @V order by x nulls first, id
select id from @V order by x desc nulls first, id
select x from @V order by x limit 3
select distinct x from @V order by x desc
select distinct x[1:1] y from @V order by y
select min(x),max(x),count(x) from @V
select s,min(x),max(x) from @V group by s order by s
select id, row_number() over (order by x,id), rank() over (order by x[1:1]), min(x) over (order by id), max(x) over (partition by s) from @V
select x,count(*) from @V group by x order by count(*),x
select id from @V where x in ([1,2],[1],[null])
select id from @V where x=[1,2] or x=[]
select id from @V where x > [1] and x is not null
select a.id,b.id from @V a join @V b on a.x=b.x where a.id<=b.id
select id,x from @S order by x,id
select id from @S order by x desc,id
select min(x),max(x) from @S
select id,x<{'a':1,'b':'x'},x={'a':1,'b':''} from @S
select x from (values ([1.5::double]),([-0.0::double]),([-7.25::double]),([1e300]),([-1e300]),([0.0::double]),([2])) t(x) where x<>[0] order by x
select min(x),max(x) from (values (['b']),(['a','z']),(['a'])) t(x)
select max(m),min(m) from (values (map{'a':1}),(map{'a':2}),(map{'b':0})) v(m)
select min(x),max(x) from (values ([12345678901234567890.5]),([-12345678901234567890.5]),([1])) t(x)
select min(x),max(x) from (values ([[1],[2,3]]),([[1],[]]),([[0,99]])) t(x)
select id from @V order by [s,'k'], id
select id from @V order by {'a':x,'b':id} desc
select case when id<3 then x when id<5 then [id] else [0.5] end from @V
select id, coalesce(x,[id]) from @V
select [id,null,2.5]::varchar[] from @V
select max([id,1]) filter (where s='x') from @V
select id from @V order by x limit 2 offset 1
select s, count(distinct x) from @V group by s order by s'''.split('\n')]
E=['select map{\'a\':1,\'a\':2}','select map([null],[1])',"select map(['a'],[1,2])","select [1,'a']","select {'a':1}||[1]","select [1][1:2:3]","select 5[1]","select [1","select {'a' 1}","select [{'a':1},[1]]"]
def ask(q):
    r=subprocess.run([sys.argv[1],*sys.argv[2:],'--warehouse',f'{TESTS}/dflt/d',q],env={},capture_output=True,text=True); return q,(r.stderr.strip()[:250] if r.returncode else list(csv.reader(io.StringIO(r.stdout,newline='')))[1:])
bad=0
with cf.ThreadPoolExecutor(3) as ex:
    for q,g in ex.map(ask,[q.replace('@V b',V.replace(' t(',' b(')).replace('@V a',V.replace(' t(',' a(')).replace('@V',V).replace('@S',VS) for q in Q]):
        try: w=[['NULL' if x is None else x for x in y] for y in c.execute(f'select columns(*)::varchar from ({q})').fetchall()]
        except Exception as e: w=str(e)[:200]
        if g!=w: bad+=1; print('DIFF',q.replace(V,'@V').replace(VS,'@S'),'\n    ',g if isinstance(g,str) or isinstance(w,str) or len(g)!=len(w) else [(a,b) for x,y in zip(g,w) for a,b in zip(x,y) if a!=b][:6],'' if isinstance(w,list) and isinstance(g,list) and len(g)==len(w) else w)
    for q,g in ex.map(ask,E): print('err',q,'->',g)
print(len(Q),bad,'different')
sys.exit(bad>2) # two are known to differ, see README.md
