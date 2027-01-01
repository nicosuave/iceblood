"""package.py [TARBALL]: installs the npm package iceblood-wasm that wasm/build.mjs packed (default dist/iceblood-wasm-*.tgz) into a new
folder, and runs package/check.js in Chromium as a plain page, from another server as from a CDN, and through Vite and webpack.

The types are compiled too. Needs npm and its registry. BROWSER=webkit runs it in WebKit. FIREFOX and GECKODRIVER name
the programs to run it in Firefox instead, with the Python package selenium."""
import functools,glob,http.server,os,re,shutil,socket,subprocess,sys,tempfile,threading,time,urllib.request
import duckdb
here=os.path.dirname(os.path.abspath(__file__)); own=os.path.join(here,'package'); package=os.path.abspath(sys.argv[1] if len(sys.argv)>1 else glob.glob(f'{here}/../../dist/iceblood-wasm-*.tgz')[-1])
app=tempfile.mkdtemp(); at=functools.partial(os.path.join,app)
def run(*c): subprocess.run(c,cwd=app,check=True)
def write(name,text): os.makedirs(os.path.dirname(at(name)),exist_ok=True); open(at(name),'w').write(text)
PAGE='<!doctype html><title>check</title>{}<script type="module" src="{}"></script>'
write('package.json','{"type":"module","private":true}')
run('npm','install','--silent','--no-audit','--no-fund',package,'typescript@5','vite@8','webpack@5','webpack-cli@7','esbuild')
for f in ('check.js','types.ts'): shutil.copy(f'{own}/{f}',at(f))
write('public/plain/none',''); duckdb.execute(f"copy (select range as n_nationkey, case range when 24 then 'VIETNAM' else 'A' || range end as n_name from range(25)) to '{at('public/plain/nation.parquet')}'")
run('npx','tsc','--noEmit','--strict','--module','nodenext','--target','es2022','--lib','es2023,esnext.disposable,dom','types.ts'); print('ok   types')
# In a server or a build, importing the package has to work, too.
run('node','--input-type=module','-e',"import {connect} from 'iceblood-wasm'; await connect().then(()=>process.exit(1),(e)=>{if(!/Node/.test(e.message)) throw e})"); print('ok   import in Node.js')
write('index.html',PAGE.format('','/check.js')); write('vite.config.js',"export default { optimizeDeps: { exclude: ['iceblood-wasm'], entries: 'check.js' }, build: { target: 'esnext', outDir: 'vite' } }")
write('webpack.config.js',"import { resolve } from 'node:path'\nexport default { mode: 'production', entry: './check.js', output: { path: resolve('webpack'), filename: 'main.js' }, performance: false }")
run('npx','vite','build','--logLevel','warn'); run('npx','webpack','--stats','errors-warnings')
shutil.copytree(at('public'),at('webpack'),dirs_exist_ok=True); write('webpack/index.html',PAGE.format('','main.js'))
# A page without a bundler has an import map. CDNs bundle apache-arrow into one file, as esbuild does here.
run('npx','esbuild','apache-arrow','--bundle','--format=esm','--outfile=plain/arrow.js','--log-level=warning')
shutil.copytree(at('node_modules/iceblood-wasm'),at('plain/iceblood-wasm')); shutil.copytree(at('plain'),at('cdn')); shutil.copytree(at('public'),at('plain'),dirs_exist_ok=True)
shutil.copy(at('check.js'),at('plain/check.js')); shutil.copytree(at('public'),at('page')); shutil.copy(at('check.js'),at('page/check.js'))
class Files(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*_): pass
    def end_headers(self): self.send_header('access-control-allow-origin','*'); super().end_headers()
class Bare(Files): # knows no type for .wasm
    extensions_map={'.js':'text/javascript','.html':'text/html','':'application/octet-stream'}
def serve(folder,kind=Files):
    s=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(kind,directory=at(folder))); threading.Thread(target=s.serve_forever,daemon=True).start(); return f'http://127.0.0.1:{s.server_port}'
def mapped(base): return '<script type="importmap">{"imports":{"iceblood-wasm":"%s/iceblood-wasm/src/index.js","apache-arrow":"%s/arrow.js"}}</script>'%(base,base)
write('plain/index.html',PAGE.format(mapped('.'),'check.js')); write('page/index.html',PAGE.format(mapped(serve('cdn')),'check.js'))
port=socket.socket(); port.bind(('127.0.0.1',0)); free=port.getsockname()[1]; port.close()
dev=subprocess.Popen(['node','node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(free),'--strictPort','--logLevel','warn'],cwd=app)
for _ in range(100):
    try: urllib.request.urlopen(f'http://127.0.0.1:{free}/').close(); break
    except OSError: time.sleep(.1)
# Every way runs what depends on how the package is loaded, and the first one everything.
some='?only=reading,files,withoutJspi'; bad=0
# Chromium reports what nothing caught in a worker as the page's own errors do, WebKit and Firefox partly on the console.
UNCAUGHT=('[JavaScript Error: ','Unhandled Promise Rejection: ')
# Firefox 162 logs this when a worker ends inside of a call through WebAssembly.promising, also where that handles every rejection. The
# check `errors`, which only the plain page runs, closes a session during a query.
ENDED='[JavaScript Error: "uncaught exception: undefined" '
def playwright():
    import serve as shared; shared.small_stack(); from playwright.sync_api import sync_playwright
    b=shared.browser(sync_playwright().start()); print(b.browser_type.name,b.version)
    def look(url):
        uncaught=[]; page=b.new_page(); page.on('pageerror',lambda e: uncaught.append(str(e)))
        page.on('console',lambda m: uncaught.append(m.text) if m.text.startswith(UNCAUGHT) else print('     ',m.text) if m.type=='error' else None); page.goto(url)
        try:
            page.wait_for_function('window.done',timeout=40000); page.wait_for_timeout(200) # for what the last check leaves
            known=next((e for e in uncaught if b.browser_type.name=='firefox' and '?only=' not in url and e.startswith(ENDED)),None)
            if known: uncaught.remove(known)
            return page.evaluate('done')+[[False,'uncaught error',e] for e in uncaught]
        finally: page.close()
    return look
def firefox():
    from selenium import webdriver
    o=webdriver.FirefoxOptions(); o.add_argument('-headless'); o.binary_location=os.environ['FIREFOX']; b=webdriver.Firefox(o,webdriver.FirefoxService(os.environ['GECKODRIVER'])); print('Firefox',b.capabilities['browserVersion'])
    def look(url):
        b.get(url); end=time.time()+40
        while time.time()<end:
            if said:=b.execute_script('return window.done'): return said
            time.sleep(.1)
        raise TimeoutError(url)
    return look
try:
    look=firefox() if 'FIREFOX' in os.environ else playwright()
    for name,url in {'plain page':serve('plain',Bare)+'/','another server':serve('page')+'/'+some,'Vite, built':serve('vite')+'/'+some,'Vite, dev server':f'http://127.0.0.1:{free}/{some}','webpack':serve('webpack')+'/'+some}.items():
        try: said=look(url)
        except Exception as e: said=[[False,'loading',str(e)]]
        for ok,what,more in said:
            if ok and what=='firstQuery' and 'GITHUB_STEP_SUMMARY' in os.environ:
                with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as out:
                    print(f'First local query in a new browser context, from connect through reading SELECT 42: {more} ms',file=out)
            bad+=not ok; print('ok  ' if ok else 'BAD ',f'{name}: {what}, {more} ms' if ok else f'{name}: {what}\n{more}',flush=True)
finally:
    dev.terminate(); dev.wait(); shutil.rmtree(app,ignore_errors=True)
print(bad,'bad'); os._exit(bad>0)
