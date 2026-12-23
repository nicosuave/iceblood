# reqlog.py BIN LAKE QFILE : when each request goes out (plain HTTP, same delays)
from place import TESTS
import subprocess,sys,re
b,l,f=sys.argv[1:]
subprocess.run(['strace','-f','-ttt','-s','500','-e','trace=sendto,write,sendmsg,writev','-o',TESTS+'/strace.out','env','-i','PATH=/usr/bin','AWS_ACCESS_KEY_ID=x','AWS_SECRET_ACCESS_KEY=y','AWS_REGION=us-east-1','AWS_ENDPOINT_URL=http://127.0.0.1:9110',b,'--warehouse','s3://'+l,'--file',f],capture_output=True)
t0=None
for x in open(TESTS+'/strace.out'):
    m=re.match(r'(\d+) +([\d.]+) .*?GET /[^/]+/(\S+) HTTP(?:.*?[Rr]ange: bytes=(\d+)-(\d+))?',x)
    if not m: continue
    t=float(m[2]); t0=t0 or t; n=int(m[5])-int(m[4])+1 if m[4] else 0
    p=re.sub(r'[0-9a-f]{8}-[0-9a-f-]{27}','',m[3])
    print(f'{(t-t0)*1e3:6.0f} {m[1][-2:]} {p:60} {n}')
