"""player.py DIR: opens what apps/notebook/web/build.sh wrote to DIR as X plays it in a post: in two nested frames of another site, with
the sandbox, permissions and sizes measured on x.com on 2027-01-01 (516 points wide in a timeline, 564 on a post's page), and in a window of
a phone's size, which X's apps open instead. Checks that the first chart is whole in the frame, that the wheel scrolls the notebook
and, at its end, the page around it, that the page keeps the keyboard until a click, that it turns dark and light with the system, and that a cell's link can be copied. Needs playwright.
CHROMIUM names another browser than playwright's own."""
import functools,http.server,os,re,sys,threading
from playwright.sync_api import sync_playwright
SANDBOX='allow-popups allow-same-origin allow-scripts allow-presentation'; ALLOW='autoplay; fullscreen; web-share'
# The names of the engine's messages to the window.
LISTEN="""window.said=[]; const W=Worker; window.Worker=class extends W { constructor(...a){ super(...a); this.addEventListener('message',({data})=>{
  if(data.module||data.over) return; if(!data.said) return said.push(['Broken']); const t=new TextDecoder().decode(data.said); const n=t.indexOf('\\n')
  said.push(Object.entries(JSON.parse(new TextDecoder().decode(data.said.subarray(n+1,n+1+Number(t.slice(0,n).split(' ')[0])))))[0]) }) } }"""
# What X adds to the address.
ADDED='autoplay=1&auto_play=true'
SETUP=['create temp view numbers as select range as n from range(500000)']
NOTEBOOK="""/* md
# A title that the frame has no room for
"""+'A line.\n\n'*40+"""*/
;

-- @bars [Numbers by remainder]
-- bar { x: "part", y: "numbers" }
select n % 5 as part, count(*) as numbers from numbers group by all order by all;

/* md
Between two charts.
*/
;

-- @lines [Numbers by another]
-- line { x: "part", y: "numbers" }
select n % 9 as part, count(*) as numbers from numbers group by all order by all;
"""
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
def serve(handler):
    s=http.server.ThreadingHTTPServer(('127.0.0.1',0),handler); threading.Thread(target=s.serve_forever,daemon=True).start(); return s.server_port
bad=0
def check(what,ok):
    global bad; bad+=not ok; print('ok  ' if ok else 'BAD ',what,flush=True)
demo=serve(functools.partial(Quiet,directory=sys.argv[1]))
tag=re.search(r'name="twitter:player" content="https://iceblood.org/demo/([^"]*)"',open(sys.argv[1]+'/index.html').read())[1]
address=f'http://127.0.0.1:{demo}/{tag}{"&" if "?" in tag else "?"}{ADDED}'
class Post(Quiet):
    def do_GET(self):
        size=int(self.path.split('/')[-1])
        self.send_response(200); self.send_header('content-type','text/html'); self.end_headers()
        frame=f'<iframe id=player src="{address}" sandbox="{SANDBOX}" allow="{ALLOW}" allowfullscreen scrolling=no style="border:0;width:100%;height:100%"></iframe>'
        self.wfile.write((f'<!doctype html><body style="margin:0;height:100vh">{frame}' if 'card' in self.path else
            f'<!doctype html><body style="margin:0;height:3000px"><input autofocus><div style="height:120px"></div><iframe id=card src="/card/{size}" allow="{ALLOW}" allowfullscreen scrolling=no style="border:0;width:{size}px;height:{size}px"></iframe>').encode())
x=serve(Post)
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
    for size in (516,564,390):
        phone=size==390
        page=b.new_page(viewport={'width':390,'height':720} if phone else {'width':1280,'height':900},has_touch=phone); errors=[]
        page.on('pageerror',lambda e: errors.append(str(e))); page.add_init_script(LISTEN)
        page.route('**/sample.json',lambda r: r.fulfill(json={'notebook':'numbers.sql','setup':SETUP})); page.route('**/numbers.sql',lambda r: r.fulfill(body=NOTEBOOK))
        page.goto(address if phone else f'http://localhost:{x}/post/{size}')
        if phone: inside=page.main_frame
        else: inside=page.frame_locator('#card').frame_locator('#player').locator('canvas').element_handle(timeout=20000).owner_frame()
        inside.wait_for_function("() => said.some(m => m[0] === 'Done')",timeout=60000); page.wait_for_timeout(800)
        wide,high=inside.evaluate('[innerWidth, innerHeight]'); name=f'{wide}x{high}'
        check(f'{name}: the first chart comes without a click',not errors and not inside.evaluate("said.some(m => m[0] === 'Failed' || m[0] === 'Broken')"))
        if len(sys.argv)>2: page.screenshot(path=f'{sys.argv[2]}/{name}.png')
        def light(): return inside.evaluate('''() => { const c = document.querySelector('canvas'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data
          let sum = 0; for (let i = 0; i < d.length; i += 4) sum += d[i]
          return sum / (d.length / 4) }''')
        looks=[light()]
        for look in ('dark','light'):
            page.emulate_media(color_scheme=look); page.wait_for_timeout(400); looks.append(light())
            if look=='dark' and len(sys.argv)>2: page.screenshot(path=f'{sys.argv[2]}/{name}-dark.png')
        check(f"{name}: it turns dark and light with the system, mean red {', '.join(f'{x:.0f}' for x in looks)}",looks[0]>170 and looks[1]<80 and looks[2]>170)
        check(f'{name}: a link opens the whole notebook',inside.evaluate("[...document.querySelectorAll('footer a')].filter(a => a.offsetParent || a.getClientRects().length).map(a => a.href).join()")==f'http://127.0.0.1:{demo}/')
        if phone: page.close(); continue
        rows=inside.evaluate('''() => { const c = document.querySelector('canvas'), g = c.getContext('2d'), k = c.width / c.clientWidth
          const d = g.getImageData(0, 0, c.width, c.height), rows = new Set()
          for (let i = 0; i < d.data.length; i += 4) { const [r, g, b] = d.data.subarray(i, i + 3); if (Math.max(r, g, b) - Math.min(r, g, b) > 60) rows.add(Math.floor(i / 4 / c.width / k)) }
          return [Math.min(...rows), Math.max(...rows), c.clientHeight] }''')
        check(f'{name}: its bars are whole in the frame, rows {rows[0]:.0f} to {rows[1]:.0f} of {rows[2]}',rows[1]-rows[0]>120 and rows[1]<rows[2]-30)
        check(f'{name}: the page keeps the keyboard',page.evaluate("document.activeElement.tagName")=='INPUT')
        shot=lambda: inside.evaluate("document.querySelector('canvas').toDataURL()")
        page.mouse.move(300,400); first=shot(); page.mouse.wheel(0,120); page.wait_for_timeout(500)
        check(f'{name}: the wheel scrolls the notebook first',shot()!=first and page.evaluate('scrollY')==0)
        for _ in range(20): page.mouse.wheel(0,200); page.wait_for_timeout(40)
        page.wait_for_timeout(700)  # Chromium sends a turn of the wheel to one of the two until it rests.
        page.mouse.wheel(0,200); page.wait_for_timeout(400); check(f'{name}: and the page at its end',page.evaluate('scrollY')>0)
        page.close()
    b.close()
print(bad,'bad'); sys.exit(bad>0)
