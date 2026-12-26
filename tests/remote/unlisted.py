#!/usr/bin/env python3
"""Folder tables and views read with credentials that may get objects but not list the bucket.

usage: unlisted.py ICEBLOOD

S3 then answers 403 instead of 404 for an object that isn't there: the version after the hinted one, the hint of a view.
Writes a table and views through a store that allows everything, then reads them through one that doesn't. A hint that is
behind has to be noticed, an unreadable newest version still fails, and a server error is never taken for a missing file."""
import os,re,subprocess,sys,threading,urllib.parse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
BIN=os.path.abspath(sys.argv[1]); DATA={}; DENIED=False; BROKEN=''
class Store(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*_): pass
    def say(self,code,body=b'',**more):
        self.send_response(code); [self.send_header(k.replace('_','-'),v) for k,v in {'Content-Length':len(body),**more}.items()]; self.end_headers()
        if self.command!='HEAD': self.wfile.write(body)
    def do_PUT(self):
        k=urllib.parse.unquote(self.path.split('?')[0]); body=self.rfile.read(int(self.headers.get('Content-Length',0)))
        if DENIED: return self.say(403)
        if self.headers.get('If-None-Match') and k in DATA: return self.say(412)
        DATA[k]=body; self.say(200,ETag='"x"')
    def do_GET(self):
        u=urllib.parse.urlparse(self.path); k=urllib.parse.unquote(u.path); q=urllib.parse.parse_qs(u.query)
        if BROKEN and k.endswith(BROKEN): return self.say(400)
        if 'list-type' in q:
            if DENIED: return self.say(403)
            at='/'+k.strip('/')+'/'; found=''.join(f'<Contents><Key>{x[len(at):]}</Key><LastModified>2026-01-01T00:00:00.000Z</LastModified><ETag>"x"</ETag><Size>{len(DATA[x])}</Size></Contents>' for x in sorted(DATA) if x.startswith(at+q.get('prefix',[''])[0]))
            return self.say(200,f'<ListBucketResult><IsTruncated>false</IsTruncated>{found}</ListBucketResult>'.encode())
        if k not in DATA: return self.say(403 if DENIED else 404)
        b=DATA[k]; n=len(b); r=re.fullmatch(r'bytes=(\d*)-(\d*)',self.headers.get('Range',''))
        if not r: return self.say(200,b,ETag='"x"')
        lo,hi=(max(n-int(r[2]),0),n-1) if not r[1] else (int(r[1]),min(int(r[2] or n),n-1))
        self.say(206,b[lo:hi+1],ETag='"x"',Content_Range=f'bytes {lo}-{hi}/{n}')
    do_HEAD=do_GET
class Server(ThreadingHTTPServer): handle_error=lambda *_: None
srv=Server(('127.0.0.1',0),Store); srv.daemon_threads=True; threading.Thread(target=srv.serve_forever,daemon=True).start()
ENV={'PATH':os.environ['PATH'],'HOME':'/nonexistent','AWS_ENDPOINT_URL':f'http://127.0.0.1:{srv.server_port}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1','NO_PROXY':'127.0.0.1'}
def ask(sql):
    r=subprocess.run([BIN,'--no-init','--folder','s3://b/lake','--mode','csv',sql],env=ENV,capture_output=True,text=True,timeout=60)
    return [x for x in r.stdout.split('\n')[1:] if x and not x.startswith('time_us')] if r.returncode==0 else 'failed: '+r.stderr.strip()
bad=0
def check(what,got,right):
    global bad
    ok=right(got) if callable(right) else got==right; bad+=not ok; print('ok  ' if ok else 'BAD ',what,'' if ok else got)
for s in ['create table t as select range a from range(1000)','create view w as select a + 1 b from t','insert into t values (5)','create or replace view w as select a + 2 b from t']:
    r=ask(s); assert not isinstance(r,str),(s,r)
hint='/b/lake/t/metadata/version-hint.text'; view='/b/lake/w/view/metadata/version-hint.text'
assert DATA[hint]==b'2' and DATA[view]==b'2',(DATA[hint],DATA[view])
DENIED=True
check('a table',ask('select count(*), sum(a) from t'),['1001,499505'])
check('by its address',ask("select count(*) from 's3://b/lake/t'"),['1001'])
check('a view',ask('select sum(b) from w'),['501507'])
DATA[hint]=DATA[view]=b'1'
check('hints that are behind',ask('select sum(b) from w'),['501507'])
check('a second statement',ask('select sum(a) from t; select sum(b) from w'),lambda g: g[-1]=='501507')
check('a table that is not there',ask('select * from nothing'),lambda g: 'status 403' in g)
DATA[hint]=DATA[view]=b'2'
BROKEN='/t/metadata/v3.metadata.json'
check('a server error for the next version',ask('select count(*) from t'),lambda g: 'status 400' in g)
print(bad,'bad'); sys.exit(bad>0)
