import http.server,json,re,sys
L=sys.argv[1]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s):
        p=s.path.split('?')[0]; m=re.fullmatch(r'/v1/namespaces/m/tables/(\w+)',p); c=200
        if p=='/v1/config': b={"defaults":{},"overrides":{}}
        elif m:
            try: f=f'{L}/{m[1]}/metadata/v1.metadata.json'; b={"metadata-location":f,"metadata":json.load(open(f))}
            except FileNotFoundError: c=404; b={"error":{"message":"no such table","type":"NoSuchTableException","code":404}}
        else: c=404; b={"error":{"message":"?","type":"x","code":404}}
        d=json.dumps(b).encode(); s.send_response(c); s.send_header('Content-Length',str(len(d))); s.send_header('Content-Type','application/json'); s.end_headers(); s.wfile.write(d)
http.server.ThreadingHTTPServer(('127.0.0.1',8181),H).serve_forever()
