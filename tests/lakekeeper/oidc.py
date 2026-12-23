import http.server,json,time,base64
from urllib.parse import parse_qs
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
K=rsa.generate_private_key(65537,2048); n=K.public_key().public_numbers()
b=lambda i:base64.urlsafe_b64encode(i.to_bytes((i.bit_length()+7)//8,'big')).rstrip(b'=').decode()
I='http://127.0.0.1:8199'
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): print(s.command,s.path,flush=True)
    def out(s,c,o):
        d=json.dumps(o).encode(); s.send_response(c); s.send_header('Content-Type','application/json'); s.send_header('Content-Length',str(len(d))); s.end_headers(); s.wfile.write(d)
    def do_GET(s):
        if 'openid-configuration' in s.path: return s.out(200,{'issuer':I,'jwks_uri':I+'/jwks','token_endpoint':I+'/token','authorization_endpoint':I+'/a','response_types_supported':['code'],'subject_types_supported':['public'],'id_token_signing_alg_values_supported':['RS256']})
        s.out(200,{'keys':[{'kty':'RSA','alg':'RS256','use':'sig','kid':'k1','n':b(n.n),'e':b(n.e)}]})
    def do_POST(s):
        f=parse_qs(s.rfile.read(int(s.headers['Content-Length'])).decode())
        if f.get('client_id')!=['ice'] or f.get('client_secret')!=['blood&=:1']: return s.out(401,{'error':'invalid_client','error_description':'wrong secret'})
        t=int(time.time()); s.out(200,{'access_token':jwt.encode({'iss':I,'sub':'svc-ice','aud':'lakekeeper','iat':t,'exp':t+300,'azp':'ice','scope':f.get('scope',[''])[0]},K,'RS256',headers={'kid':'k1'}),'token_type':'Bearer','expires_in':300})
http.server.ThreadingHTTPServer(('127.0.0.1',8199),H).serve_forever()
