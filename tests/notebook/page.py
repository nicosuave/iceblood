"""page.py DIR: opens what apps/notebook/web/build.sh wrote to DIR in Chromium, with JSPI and without it, and checks that the prepared
notebook runs, that a long result scrolls and that a query can be stopped. Needs playwright. CHROMIUM names another browser
than playwright's own."""
import functools,http.server,os,sys,threading
from playwright.sync_api import sync_playwright
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
s=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=sys.argv[1])); threading.Thread(target=s.serve_forever,daemon=True).start()
# What the engine says to the window, by the names of the messages.
LISTEN="""window.said=[]; const W=Worker; window.Worker=class extends W { constructor(...a){ super(...a); this.addEventListener('message',({data})=>{
  if(!data.said) return said.push(['Broken',data]); const t=new TextDecoder().decode(data.said); const n=t.indexOf('\\n'); const m=JSON.parse(new TextDecoder().decode(data.said.subarray(n+1,n+1+Number(t.slice(0,n).split(' ')[0]))));
  said.push(Object.entries(m)[0]) }) } }"""
bad=0
def check(what,ok):
    global bad; bad+=not ok; print('ok  ' if ok else 'BAD ',what,flush=True)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
    for suspends in (True,False):
        page=b.new_page(viewport={'width':1360,'height':900}); errors=[]; page.on('pageerror',lambda e: errors.append(str(e))); page.add_init_script(LISTEN)
        if not suspends: page.route('**/host.js',lambda r: r.fulfill(content_type='text/javascript',body=r.fetch().text().replace("typeof WebAssembly.Suspending === 'function'",'false')))
        said=lambda kind: page.evaluate('k => said.filter(m => m[0] === k).map(m => m[1])',kind)
        until=lambda kind,n: page.wait_for_function('([k, n]) => said.filter(m => m[0] === k).length >= n',arg=[kind,n],timeout=60000)
        page.goto(f'http://127.0.0.1:{s.server_port}/'); until('Done',4)
        check('the notebook runs, '+('with' if suspends else 'without')+' JSPI',not said('Failed') and not said('Broken') and not errors)
        last=said('Done')[-1]['table']; check('the last result stays with the engine',last['rows']>400000 and last['result']>0)
        for _ in range(12): page.mouse.move(800,500); page.mouse.wheel(0,250); page.wait_for_timeout(60)
        page.mouse.click(700,560); page.keyboard.press('Control+ArrowDown'); until('Rows',1)
        check('its end is fetched',any(r['span']['row']>400000 for r in said('Rows')))
        page.mouse.click(688,800); page.wait_for_timeout(300); page.keyboard.type('select sum(a.range * b.range) from range(3000000) a, range(100000) b'); page.keyboard.press('Control+Enter'); page.wait_for_timeout(500)
        page.keyboard.press('Control+.'); until('Ready',2); check('a query is stopped, and another engine is there',len(said('Done'))==4 and not errors)
        page.close()
    b.close()
print(bad,'bad'); sys.exit(bad>0)
