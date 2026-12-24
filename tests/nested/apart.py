"""Random lists and structs put together from columns, literals and each other, then taken apart: fields, elements, UNNEST of
several lists, lambdas that give or filter structs, grouping, joins, text and JSON, against DuckDB. Needs no tables."""
import random,subprocess,sys
import duckdb
BIN,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
R=random.Random(SEED)
D=duckdb.connect()
SRC="""(select i::int as i, (case when i % 7 <> 0 then i * 3 end)::bigint as n, case when i % 5 <> 0 then 'w' || (i % 11) end as t, 't' || i as u,
 (i / 4)::decimal(30, 2) as w, i % 3 = 0 as b, case when i % 6 <> 0 then list_transform(range(i % 4), lambda x: (x + i)::bigint) end as l,
 case when i % 4 <> 0 then string_split('p,q' || repeat(',r', (i % 3)::int), ',') end as s,
 case when i % 8 <> 0 then [{'a': i::bigint, 'c': 'k' || (i % 9)}, {'a': null, 'c': 'm'}] end as o from range(%d) r(i))"""
LEAF={'int':['n','n + i','i::bigint','7::bigint','null::bigint'],'text':['t','u','t || u',"'z'",'upper(t)','null::varchar'],'wide':['w','w + 1','1.5::decimal(30,2)']}
def typ(d):
    k=R.random()
    if d==0 or k<.35: return R.choice(list(LEAF))
    if k<.65: return ('list',typ(d-1))
    return ('struct',[(f,typ(d-1)) for f in 'abc'[:R.randint(1,3)]])
def make(t):
    if isinstance(t,str): return R.choice(LEAF[t])
    if t[0]=='list':
        if t[1]=='int' and R.random()<.4: return R.choice(['l','list_transform(l, lambda x: x + n)','list_transform(l, lambda x: x + 1)','l[1:2]'])
        if t[1]=='text' and R.random()<.4: return 's'
        return '['+', '.join(make(t[1]) for _ in range(R.randint(1,3)))+']'
    return '{'+', '.join(f"'{f}': {make(x)}" for f,x in t[1])+'}'
def named(t):
    """The type `t` in SQL."""
    if isinstance(t,str): return {'int':'bigint','text':'varchar','wide':'decimal(30,2)'}[t]
    if t[0]=='list': return named(t[1])+'[]'
    return 'struct('+', '.join(f'{f} {named(x)}' for f,x in t[1])+')'
def shape(t):
    """The same as `from_json` takes it."""
    if isinstance(t,str): return '"'+named(t)+'"'
    if t[0]=='list': return '['+shape(t[1])+']'
    return '{'+', '.join(f'"{f}": {shape(x)}' for f,x in t[1])+'}'
def take(e,t):
    """A single value, or text, of `e`."""
    while not isinstance(t,str):
        if R.random()<.15: return f'({e})::varchar'
        if t[0]=='list':
            if R.random()<.2: return f'len({e})'
            e,t=f'({e})[{R.randint(1,3)}]',t[1]
        else:
            f,x=R.choice(t[1]); e,t=f'({e}).{f}',x
    return e
def lists():
    k=R.random()
    if k<.2: return 'l','int'
    if k<.3: return 's','text'
    if k<.45: return 'o',('struct',[('a','int'),('c','text')])
    if k<.6:
        t=('struct',[('v','int'),('g',R.choice(['int','text']))])
        return "list_transform(l, lambda x: {'v': x, 'g': %s})"%make(t[1][1][1]),t
    if k<.7: return 'list_filter(o, lambda x: x.a %% %d = 0 or x.c = \'m\')'%R.randint(1,4),('struct',[('a','int'),('c','text')])
    if k<.75: return 'list_transform(o, lambda x: x)',('struct',[('a','int'),('c','text')])
    if k<.8: return "list_transform(l, lambda x: {'q': l, 'r': {'x': x, 'y': t}})",('struct',[('q',('list','int')),('r',('struct',[('x','int'),('y','text')]))])
    t=typ(1); return '['+', '.join(make(t) for _ in range(R.randint(1,3)))+']',t
def query():
    src=SRC.replace('%d',str(R.choice([5,60,3000,9000]))).replace('%%','%')
    k=R.random()
    if k<.25:
        t=typ(3); e=make(t); s=R.choice([1,1,3])
        if k<.08: return f"select i, to_json(x) j, x::varchar v from (select i, {e} x from {src}) where i % {s} = 0"
        if k<.12: return f"select i, json_object('a', n, 'b', t, 'c', w, 'd', 1.5, 'e', b, 'f', u) j, json_array(i / 8, t, n) k from {src}"
        if k<.16: return f"select i, to_json(l) a, l::varchar b, to_json(o) c, o::varchar d, to_json(s) e, s::varchar f from {src}"
        j=R.choice(["to_json(x)","replace(to_json(x)::varchar, ':', ' : ')::json"])
        how=R.choice(['cast','try_cast','from_json'])
        read=f"from_json({j}, '{shape(t)}')" if how=='from_json' else f"{how}({j} as {named(t)})"
        return f"select i, {take('y',t)} p, {take('y',t)} q, y from (select i, {read} y from (select i, {e} x from {src}))"
    if k<.45:
        t=typ(3); e=make(t)
        return f"select i, {take('x',t)} p, {R.choice([take('x',t),'x'])} q from (select i, {e} x from {src}) where i % {R.randint(1,5)} = 0"
    if k<.52:
        t=typ(2); return f"select x, count(*) c, min(i) m from (select i, {make(t)} x from {src}) group by x"
    if k<.6:
        t=typ(2); return f"select a.i, {take('x',t)} p, x from (select i, {make(t)} x from {src}) a join range(4) z(j) on a.i % 5 = z.j"
    if k<.7:
        a,t=lists(); return f"select i, {take('x',('list',t))} p, len(x) c, x from (select i, {a} x from {src})"
    m=[lists() for _ in range(R.randint(1,3))]
    out=', '.join(take(f'u{j}',t)+f' p{j}' for j,(_,t) in enumerate(m))
    if R.random()<.3:
        names=', '.join(f'u{j}' for j in range(len(m)))
        a,t=m[0]
        kind=R.choice([', unnest','cross join unnest'])
        return f"select i, {take('u0',t)} p0, pos from {src} v {kind}({a}) with ordinality z(u0, pos)"
    return f"select i, {R.choice(['t','n'])} k, {out} from (select i, t, n, "+', '.join(f'unnest({a}) u{j}' for j,(a,_) in enumerate(m))+f" from {src})"
bad=refused=0
for q in range(N):
    text=query()
    # Rows as text, sorted, by a digest that both have.
    try: cols=[d[0] for d in D.execute(f"describe {text}").fetchall()]
    except duckdb.Error:
        refused+=1
        continue
    line=" || '~' || ".join(f"coalesce({c}::varchar, 'NULL')" for c in cols)
    full=f"select md5(coalesce(string_agg(r, '|' order by r), '')) as d, count(*) as c from (select {line} as r from ({text}))"
    want=D.execute(full).fetchall()[0]
    p=subprocess.run([BIN,'--no-init',full],capture_output=True,text=True)
    got=p.stdout.split('\n')[1:2]
    if p.returncode or got!=[f'{want[0]},{want[1]}']:
        bad+=1; print('DIFFERS',got,want,p.stderr[:200]); print(text)
print(f'seed {SEED}: {N-refused} queries, {bad} wrong, {refused} refused by DuckDB')
sys.exit(bad>0)
