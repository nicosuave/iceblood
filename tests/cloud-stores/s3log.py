from place import T
import sys,os,re,glob
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import unquote,urlsplit
P,LOG=int(sys.argv[1]),open(sys.argv[2],'a',buffering=1)
class H(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(s,*a): pass
    def do_GET(s):
        LOG.write(re.sub(r'\d{8}T\d{6}Z|Signature=\w+','#',s.command+' '+s.path+'|'+'|'.join(f'{k}: {v}' for k,v in s.headers.items()))+'\n')
        u=urlsplit(s.path); fn=T+'/lake/gs'+unquote(u.path).replace('/lake/','/lake/',1)
        if u.query or not os.path.isfile(fn): s.send_response(404); s.send_header('Content-Length','0'); s.end_headers(); return
        sz=os.path.getsize(fn); x,y=0,sz; g=s.headers.get('Range')
        if g: a,b=g[6:].split('-'); x,y=int(a),min(int(b)+1,sz)
        s.send_response(206 if g else 200); s.send_header('Content-Length',str(y-x)); s.end_headers()
        if s.command!='HEAD': f=open(fn,'rb'); f.seek(x); s.wfile.write(f.read(y-x))
    do_HEAD=do_GET
class S(ThreadingHTTPServer): request_queue_size=256; daemon_threads=True
S(('127.0.0.1',P),H).serve_forever()
