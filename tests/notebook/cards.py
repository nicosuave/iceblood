"""cards.py DIR: takes the picture of each notebook that X shows in a post before its player starts: DIR/card.png, and DIR/NAME/card.png for
every DIR/NAME/index.html. DIR is what apps/notebook/web/build.sh wrote. Each is the player after its first result, so this reads the notebooks' public
tables, and fails for a notebook whose first result doesn't come. Needs playwright. CHROMIUM names another browser than playwright's own."""
import functools,http.server,os,sys,threading
from pathlib import Path
from playwright.sync_api import sync_playwright
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
root=Path(sys.argv[1]); s=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=root)); threading.Thread(target=s.serve_forever,daemon=True).start()
# Nothing runs, and a cell has come back.
SHOWN="() => window.said?.some(m => m === 'Done' || m === 'Failed')"
LISTEN="""window.said=[]; const W=Worker; window.Worker=class extends W { constructor(...a){ super(...a); this.addEventListener('message',({data})=>{
  if(!data.said) return said.push('Failed'); const t=new TextDecoder().decode(data.said.subarray(0,200)); said.push(t.slice(t.indexOf('\\n')+1).match(/\\w+/)?.[0]) }) } }"""
bad=0
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM'))
    for page in [root/'index.html']+sorted(root.glob('*/index.html')):
        at=page.parent.relative_to(root).as_posix(); p=b.new_page(viewport={'width':564,'height':564},device_scale_factor=2); p.add_init_script(LISTEN)
        try:
            p.goto(f'http://127.0.0.1:{s.server_port}/{"" if at=="." else at+"/"}?player&run'); p.wait_for_function(SHOWN,timeout=120000); p.wait_for_timeout(1500)
            if 'Failed' in p.evaluate('said'): raise Exception('its query failed')
            p.screenshot(path=page.parent/'card.png'); print('ok  ',at,flush=True)
        except Exception as e: bad+=1; print('BAD ',at,str(e).split('\n')[0],flush=True)
        p.close()
    b.close()
sys.exit(bad>0)
