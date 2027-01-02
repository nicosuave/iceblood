"""page.py DIR: opens what apps/notebook/web/build.sh wrote to DIR in Chromium, with JSPI and without it, and checks that a
notebook runs, that cells further down wait until they are seen, that a long result scrolls, that a query can be stopped, that
the sidebar lies over the page of a narrow window, and that a file and a link open. Needs playwright. CHROMIUM names another browser than playwright's own."""
import functools,http.server,json,os,sys,threading,time
from pathlib import Path
from urllib.parse import quote
from playwright.sync_api import sync_playwright
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_HEAD(self): self.slow() if self.path.startswith('/slow/') else super().do_HEAD()
    def do_GET(self): self.slow() if self.path.startswith('/slow/') else super().do_GET()
    def slow(self):
        # A small table that takes as long as one far away.
        time.sleep(0.4); body=b'n\n'+b''.join(b'%d\n'%i for i in range(1000)); at=self.headers.get('Range'); part=body
        if at:
            a,z=at.removeprefix('bytes=').split('-'); a,z=(int(a),min(int(z or len(body)),len(body)-1)) if a else (max(0,len(body)-int(z)),len(body)-1); part=body[a:z+1]
        self.send_response(206 if at else 200); self.send_header('Content-Length',str(len(part))); self.send_header('Accept-Ranges','bytes')
        if at: self.send_header('Content-Range',f'bytes {a}-{z}/{len(body)}')
        self.end_headers()
        if self.command=='GET': self.wfile.write(part)
s=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=sys.argv[1])); threading.Thread(target=s.serve_forever,daemon=True).start()
# What the engine says to the window, by the names of the messages.
LISTEN="""window.said=[]; const W=Worker; window.Worker=class extends W { constructor(...a){ super(...a); this.addEventListener('message',({data})=>{
  if(data.module||data.over) return; if(!data.said) return said.push(['Broken',data]); const t=new TextDecoder().decode(data.said); const n=t.indexOf('\\n'); const m=JSON.parse(new TextDecoder().decode(data.said.subarray(n+1,n+1+Number(t.slice(0,n).split(' ')[0]))));
  said.push(Object.entries(m)[0]) }) } }"""
SETUP=['create temp view numbers as select range as n from range(500000)']
NOTEBOOK="""-- @parts
select n % 5 as part, count(*) as numbers from numbers group by all order by all;

-- @bars
-- bar { x: "part", y: "numbers" }
select * from parts;

/* md
"""+'A line.\n\n'*60+"""*/
;

-- @every
select * from numbers order by n;
"""
bad=0
def check(what,ok):
    global bad; bad+=not ok; print('ok  ' if ok else 'BAD ',what,flush=True)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
    for suspends in (True,False):
        page=b.new_page(viewport={'width':1360,'height':900}); errors=[]; page.on('pageerror',lambda e: errors.append(str(e))); page.add_init_script(LISTEN)
        if not suspends: page.route('**/host.js',lambda r: r.fulfill(content_type='text/javascript',body=r.fetch().text().replace("typeof WebAssembly.Suspending === 'function'",'false')))
        page.route('**/sample.json',lambda r: r.fulfill(json={'notebook':'numbers.sql','setup':SETUP})); page.route('**/numbers.sql',lambda r: r.fulfill(body=NOTEBOOK)); page.route('**/a-century-of-television/notebook.sql',lambda r: r.fulfill(body='select count(*) as tv from numbers;'))
        said=lambda kind: page.evaluate('k => said.filter(m => m[0] === k).map(m => m[1])',kind)
        until=lambda kind,n: page.wait_for_function('([k, n]) => said.filter(m => m[0] === k).length >= n',arg=[kind,n],timeout=60000)
        page.goto(f'http://127.0.0.1:{s.server_port}/'); until('Done',2); page.wait_for_timeout(1000)
        check('a cell further down waits',len(said('Done'))==2)
        page.mouse.move(800,500)
        for _ in range(30): page.mouse.wheel(0,250); page.wait_for_timeout(60)
        until('Done',3)
        check('the notebook runs, '+('with' if suspends else 'without')+' JSPI',not said('Failed') and not said('Broken') and not errors)
        last=said('Done')[-1]['table']; check('the last result stays with the engine',last['rows']>400000 and last['result']>0)
        page.mouse.click(430,560); page.keyboard.press('Control+ArrowDown'); until('Rows',1)
        check('its end is fetched',any(r['span']['row']>400000 for r in said('Rows')))
        page.mouse.click(688,800); page.wait_for_timeout(300); page.keyboard.type('select sum(a.range * b.range) from range(3000000) a, range(100000) b'); page.keyboard.press('Control+Enter'); page.wait_for_timeout(500)
        page.keyboard.press('Control+.'); until('Ready',2); check('a query is stopped, and another engine is there',len(said('Done'))==3 and not errors)
        # Without the title bar, whose button keeps a mark after a key. The button at the left opens the sidebar.
        page.set_viewport_size({'width':390,'height':800}); page.wait_for_timeout(800); page.mouse.move(200,790); page.wait_for_timeout(400); body={'x':0,'y':50,'width':390,'height':700}; closed=page.screenshot(clip=body)
        for how in ('Escape','a click beside it'):
            page.mouse.click(24,20); page.mouse.move(200,790); page.wait_for_timeout(500); check('the sidebar opens in a narrow window',page.screenshot(clip=body)!=closed)
            page.keyboard.press('Escape') if how=='Escape' else page.mouse.click(375,500)
            page.mouse.move(200,790); page.wait_for_timeout(500); check('and closes by '+how,page.screenshot(clip=body)==closed)
        # A file of the user's own, by the button's chooser, and a link to a cell.
        page.set_viewport_size({'width':1360,'height':900}); page.wait_for_timeout(500); done=len(said('Done'))
        page.on('filechooser',lambda c: c.set_files({'name':'Bus riders.csv','mimeType':'text/csv','buffer':b'city,riders\nMadrid,1000\nNew York,2500\n'})); page.mouse.click(236,60); page.wait_for_timeout(300); page.mouse.click(272,136); until('Done',done+2)
        own=said('Done')[-1]['table']; check('a chosen file is a table',own['names']==['city','riders'] and own['rows']==2)
        done=len(said('Done')); page.goto(f'http://127.0.0.1:{s.server_port}/#sql='+quote('-- @two\nselect 1 + 1 as a;\nselect a * 21 as b from two;')); page.wait_for_function("() => said.filter(m => m[0] === 'Done').at(-1)?.[1].table.names[0] === 'b'",timeout=60000)
        check('a link opens its cells',len(said('Done'))==done+2 and not errors)
        page.set_viewport_size({'width':1360,'height':900}); page.goto(f'http://127.0.0.1:{s.server_port}/'); until('Done',2); page.evaluate('window.same = true')
        # Another notebook of the list: the page, the window and the engine stay.
        last=lambda name: page.wait_for_function("name => said.filter(m => m[0] === 'Done').at(-1)?.[1].table.names[0] === name",arg=name,timeout=60000)
        page.mouse.click(120,206); page.wait_for_url('**/a-century-of-television/'); last('tv')
        check('another notebook opens without loading the page again',page.evaluate('same') and len(said('Ready'))==1 and page.title().startswith('A century of television') and not errors)
        done=len(said('Done')); page.go_back(); page.wait_for_function("() => document.title.startsWith('Query')"); until('Done',done+2); page.go_forward(); page.wait_for_function("() => document.title.startsWith('A century')"); last('tv')
        check('back and forward change it',page.evaluate('same') and len(said('Ready'))==1 and not errors)
        page.go_back(); last('part'); page.mouse.click(430,300); page.keyboard.press('Escape'); page.keyboard.press('b'); page.keyboard.press('Enter'); page.keyboard.type('select sum(a.range * b.range) from range(3000000) a, range(100000) b'); page.keyboard.press('Control+Enter'); page.wait_for_timeout(700)
        going=len(said('Done')); page.mouse.click(120,206); until('Ready',2); last('tv')
        check('a query of the notebook before is stopped',page.evaluate('same') and not errors)
        page.goto(f'http://127.0.0.1:{s.server_port}/#sql='+quote('-- @two\nselect 1 + 1 as a;\nselect a * 21 as b from two;')); page.wait_for_function("() => said.filter(m => m[0] === 'Done').at(-1)?.[1].table.names[0] === 'b'",timeout=60000)
        check('window ABI rejects incompatible frame sizes',page.evaluate('''async () => {
          const { checkLayout } = await import('/canvas.js')
          try { checkLayout({notebook_stride: () => 0}) } catch (e) { return /layout/.test(e.message) }
          return false
        }'''))
        inspect=page.get_by_role('button',name='Inspect results',exact=True)
        inspect.wait_for(state='attached')
        inspect.press('Enter')
        page.get_by_role('button',name='Close the panel',exact=True).first.wait_for(state='attached')
        check('screen-reader action opens the panel',inspect.count()==0)
        page.locator('canvas').focus()
        page.keyboard.press('Enter')
        page.wait_for_function("document.activeElement.id === 'editor'")
        page.keyboard.press('Control+a')
        page.locator('#editor').evaluate('''e => {
          const data = "select '東京' as city"
          e.dispatchEvent(new CompositionEvent('compositionstart'))
          e.dispatchEvent(new InputEvent('input', {data: '東', isComposing:true}))
          e.dispatchEvent(new CompositionEvent('compositionend', {data}))
          e.dispatchEvent(new InputEvent('input', {data, inputType:'insertFromComposition'}))
        }''')
        check('one IME commit replaces the selection',page.locator('#editor').input_value()=="select '東京' as city")
        page.keyboard.press('Control+Enter')
        page.wait_for_function("() => said.filter(m => m[0] === 'Done').at(-1)?.[1].table.names[0] === 'city'")
        check('the composed cell runs',not errors)
        check('retained files survive later queries and reading another result',page.evaluate(Path(__file__).with_name('spill.js').read_text(),suspends))
        check('queries go beside each other in one engine' if suspends else 'queries go one after another',page.evaluate(Path(__file__).with_name('beside.js').read_text(),suspends))
        page.close()
    b.close()
print(bad,'bad'); sys.exit(bad>0)
