"""features.py WASM SET: what a page does besides reading a folder of tables, with JSPI and without it. SET is one of make.py's h sets.

A REST catalog with a token and vended keys, a page's own files, errors and the session after them, refused writes, spilling,
statements sent together, refused requests, a server without CORS, closing a session during a query, and the demo page."""
import base64,os,re,shutil,sys,time; import serve
import duckdb,pyarrow as pa
from playwright.sync_api import sync_playwright
serve.wasm,name=sys.argv[1:3]; here=serve.start(); plain=f'{serve.root}/plain/{name}'; bad=0; native=duckdb.connect()
os.makedirs(f'{serve.root}/plain/closed',exist_ok=True); shutil.copy(f'{plain}/nation.parquet',f'{serve.root}/plain/closed/')
def check(what,got,want):
    global bad; ok=want(got) if callable(want) else got==want; bad+=not ok; print('ok  ' if ok else 'BAD ',what,'' if ok else f'{str(got)[:400]}',flush=True)
native_rows=lambda q: native.execute(q).fetchall()
GROUPS="select count(*), sum(s)::double, max(l_orderkey) from (select l_orderkey, l_linenumber, sum(l_quantity) as s from {} group by all)" # spills at 300 MB
BIG="select l_orderkey, l_linenumber, l_comment, row_number() over (order by l_comment, l_orderkey, l_linenumber) as n from {} qualify n % 100000 = 0 order by n"
with sync_playwright() as pw:
    for suspend in (True,False):
        page=serve.page(pw,here); print('with JSPI' if suspend else 'without JSPI')
        page.evaluate("""async (here) => {
          Object.assign(window, await import('/js/iceblood.js'))
          const text = (b) => { let s = ''; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768)); return btoa(s) }
          window.open_ = async (o) => { window.db = await Client.open({ module: here + '/iceblood.wasm', ...o }) }
          window.ask = async (sql) => { try { const r = await db.query(sql); return { rows: text(r.arrow), stats: r.stats } } catch (e) { return { error: e.message, state: e.sqlstate, line: e.line, column: e.column } } }
        }""",here)
        def opened(**o): t=time.time(); page.evaluate('open_',{'suspend':suspend,**o}); return time.time()-t
        def ask(q):
            r=page.evaluate('ask',q)
            if 'error' in r: return r
            b=base64.b64decode(r['rows']); t=pa.ipc.open_stream(b).read_all() if b else None
            return list(zip(*(c.to_pylist() for c in t.columns))) if t is not None else []
        if not suspend:
            # The test server supplies COOP and COEP. Count real clock reads in a disposable worker.
            idle=page.evaluate('''async () => {
              const source = `import { Host } from '${location.origin}/js/host.js'
                const host = new Host(false)
                const now = performance.now.bind(performance)
                let reads = 0
                Object.defineProperty(performance, 'now', { value: () => { reads++; return now() } })
                const before = now()
                host.waitHere(15)
                postMessage({ elapsed: now() - before, reads })`
              const url = URL.createObjectURL(new Blob([source], {type: 'text/javascript'}))
              const worker = new Worker(url, {type: 'module'})
              try {
                return await new Promise((resolve, reject) => {
                  worker.onmessage = e => resolve(e.data)
                  worker.onerror = e => reject(new Error(e.message))
                })
              } finally { worker.terminate(); URL.revokeObjectURL(url) }
            }''')
            check('idle retry waits without polling',idle,lambda r: r['elapsed']>=14 and r['reads']<10)
        check('open',opened(),lambda s: s<20)
        check('no table without a catalog',ask('select * from nation'),lambda r: 'error' in r)
        check('ATTACH',ask(f"ATTACH '' AS c (TYPE iceberg, URI '{here}/catalog', TOKEN 'letmein', DEFAULT_SCHEMA '{name}')"),[])
        check('USE',ask(f'USE c.{name}'),[])
        q='select n_name, count(*), sum(c_acctbal)::double from {} join {} on n_nationkey = c_nationkey group by all order by 1'
        check('tables of a REST catalog',ask(q.format('nation','customer')),lambda r: [x[:2] for x in r]==[x[:2] for x in native_rows(q.format(f"'{plain}/nation.parquet'",f"'{plain}/customer.parquet'"))])
        check('a table that is not there',ask('select * from nothing'),lambda r: r.get('state')=='42P01')
        ask(f"ATTACH '' AS wrong (TYPE iceberg, URI '{here}/catalog', TOKEN 'no')")
        # A limit has to be reached before the end of the stack. Only WebKit's small stack is a reason to refuse 45.
        for what,nested in {
            'parentheses':lambda n: 'select '+'('*n+'1'+')'*n,
            'subqueries':lambda n: 'select x + 1 as x from ('*n+'select 1 as x'+')'*n,
            'scalar subqueries':lambda n: 'select '+'(select 1 + '*n+'1'+')'*n,
            'functions':lambda n: 'select '+'abs('*n+'1'+')'*n,
            'CASE':lambda n: 'select '+'case when true then '*n+'1'+' end'*n,
            'lists':lambda n: 'select '+'['*n+'1'+']'*n,
            'CTEs':lambda n: 'with a0 as (select 1 as x)'+''.join(f', a{i} as (select x + 1 as x from a{i-1})' for i in range(1,n))+f' select * from a{n-1}',
            'unions':lambda n: '('*n+'select 1'+' union all select 1)'*n,
            'joins':lambda n: 'select count(*) from '+'('*n+'(select 1 as x) t'+''.join(f' join (select 1 as x) t{i} on true)' for i in range(n)),
        }.items():
            for n in (17,45,100,150,190,196,250):
                r=ask(nested(n)); check(f'{n} nested {what}',r,lambda r: isinstance(r,list) and len(r)>0 or (n>45 or os.environ.get('BROWSER')=='webkit') and re.search('nested too deeply|query is too (deep|large)',r.get('error','')))
                if isinstance(r,dict) and r.get('state')=='08006': raise SystemExit(f'the engine stopped at {n} nested {what}: {r}')
        check('a wrong token',ask(f'select * from wrong.{name}.nation'),lambda r: '401' in r.get('error',''))
        urls=page.evaluate("""async (u) => { const b = await (await fetch(u)).blob(); return [await db.addFile('a b.parquet', b), await db.addFile('n.parquet', new Uint8Array(await b.arrayBuffer())), await db.addFile('t.csv', new Blob(['a,b\\n1,x\\n2,y\\n']))] }""",f'{here}/plain/{name}/nation.parquet')
        for u in urls[:2]: check('a file of the page',ask(f"select count(*), max(n_name) from '{u}'"),[(25,'VIETNAM')])
        check('a CSV file of the page',ask(f"select sum(a)::bigint, max(b) from '{urls[2]}'"),[(3,'y')])
        check('where an error is',ask('select 1,\n  nope from nation'),lambda r: (r.get('line'),r.get('column'))==(2,3))
        check('the session after it',ask('select 42::int'),[(42,)])
        check('rows as text',page.evaluate("(q) => db.show(q, 2).then(({ names, types, rows, stats }) => [names, types, rows, stats.rows])","select i as a, 'x\"' as b, null::int as c from range(5) t(i) order by i"),[['a','b','c'],['BIGINT','VARCHAR','INTEGER'],[['0','x"',None],['1','x"',None]],5])
        check('INSERT',ask('insert into nation select * from nation'),lambda r: r.get('state')=='25006' and 'WebAssembly' in r['error'])
        check('CREATE TABLE',ask('create table t (a int)'),lambda r: r.get('state')=='25006')
        # Without a second thread the rows are written after the query, not beside it.
        ask('create temp table held as select range as a, range % 3 as b from range(300000)')
        check('a temporary table',ask('select count(*), sum(a)::bigint from held'),[(300000,44999850000)])
        check('INSERT into it',ask('insert into held values (1, 2)'),lambda r: r.get('state')=='25006')
        check('DROP TABLE of it',ask('drop table held'),[])
        many=page.evaluate("(qs) => Promise.all(qs.map(ask))",[f'select {i}::int as a' for i in range(20)])
        check('statements sent together',[pa.ipc.open_stream(base64.b64decode(r['rows'])).read_all()[0][0].as_py() for r in many],list(range(20)))
        serve.refusals[:]=[503,503]; check('a server that is busy at first',ask(f"select count(*) from '{here}/plain/{name}/region.parquet'"),[(5,)]); serve.refusals.clear()
        check('a file that is not there',ask(f"select * from '{here}/plain/{name}/none.parquet'"),lambda r: 'error' in r)
        check('a server without CORS',ask(f"select * from '{here.replace('localhost','127.0.0.1')}/plain/closed/nation.parquet'"),lambda r: 'error' in r)
        # A public bucket of Google's without CORS rules: only the JSON API answers.
        asked={'plain':0,'api':0}; body=open(f'{plain}/nation.parquet','rb').read()
        def google(route):
            q=route.request; api='/storage/v1/b/open/o/a%20b%2Fnation.parquet?alt=media' in q.url; asked['api' if api else 'plain']+=1
            if not api: return route.abort()
            cors={'access-control-allow-origin':'*','access-control-allow-headers':'range, if-match','access-control-expose-headers':'ETag, Content-Range, Content-Length','etag':'CAE='}
            if q.method=='OPTIONS': return route.fulfill(status=200,headers=cors)
            m=re.match(r'bytes=(\d*)-(\d*)$',q.headers.get('range','')); n=len(body); lo,hi=0,n
            if m: lo,hi=(max(0,n-int(m[2])),n) if m[1]=='' else (int(m[1]),min(int(m[2])+1,n) if m[2] else n); cors['content-range']=f'bytes {lo}-{hi-1}/{n}'
            route.fulfill(status=206 if m else 200,headers={**cors,'content-length':str(hi-lo)},body=b'' if q.method=='HEAD' else body[lo:hi])
        page.context.route('https://storage.googleapis.com/**',google)
        refused=[] # requests that were under way together may each be refused, later ones go to the API at once
        for _ in range(2): check("a Google bucket without CORS rules",ask("select count(*), max(n_name) from 'gs://open/a b/nation.parquet'"),[(25,'VIETNAM')]); refused.append(asked['plain'])
        check('refusals are remembered',(refused[0]>0,refused[0]==refused[1],asked['api']>0),(True,True,True)); page.context.unroute('https://storage.googleapis.com/**')
        check('the session after them',ask('select count(*) from region'),[(5,)])
        page.evaluate('() => db.close()'); opened(memory=300,cache=50)
        ask(f"ATTACH '' AS c (TYPE iceberg, URI '{here}/catalog', TOKEN 'letmein')"); ask(f'USE c.{name}')
        check('groups beyond its memory',ask(GROUPS.format('lineitem')),native_rows(GROUPS.format(f"'{plain}/lineitem.parquet'")))
        r=page.evaluate("async (q) => { const p = ask(q); setTimeout(() => db.close(), 50); return p }",BIG.format('lineitem')); check('closed during a query',r.get('error'),'the session was closed')
        opened(); check('a session after that',ask('select 1::int'),[(1,)]); page.close()
    # The demo page
    page=serve.page(pw,here); page.goto(here+'/js/index.html'); page.wait_for_function("document.getElementById('status').textContent=='Ready'",timeout=60000)
    said=lambda: page.inner_text('#status')
    def press(what): page.click(what); page.wait_for_function("!document.getElementById('run').disabled")
    press('#run'); check('the page runs its first query',page.inner_text('#result td:nth-child(2)'),'499999500000')
    page.set_input_files('#files',f'{plain}/nation.parquet'); page.wait_for_function("document.getElementById('sql').value.includes('nation')"); page.wait_for_function("!document.getElementById('run').disabled")
    press('#run'); check('the page reads a file',page.locator('#result tbody tr').count(),25)
    for _ in range(2):
        for k,v in {'uri':f'{here}/catalog','token':'letmein','schema':name}.items(): page.fill(f'[name={k}]',v)
        press('#catalog button'); page.fill('#sql',"select r_regionkey, '<b>' as x, null as n from region"); press('#run')
        check('the page attaches a catalog',(page.locator('#result tbody tr').count(),page.inner_text('#result td:nth-child(2)'),page.inner_text('#result td:nth-child(3)')),(5,'<b>','NULL'))
    page.fill('#sql','select 1,\n nope'); press('#run'); check('the page says where an error is',said(),lambda t: t.startswith('Line 2, column 2'))
print(bad,'bad'); os._exit(bad>0)
