import socket,time,threading,os
# raw drain so the client costs little
def drain(k,qid,sql,codec,n,out,ev):
    s=socket.create_connection(('127.0.0.1',8123)); a=f'Accept: application/vnd.apache.arrow.stream; codecs="{codec}"\r\n'
    if k==0: s.sendall(f'POST /v1/query HTTP/1.1\r\nConnection: close\r\nIceblood-Query-Id: {qid}\r\nIceblood-Max-Streams: {n}\r\n{a}Content-Length: {len(sql)}\r\n\r\n{sql}'.encode())
    else: ev.wait(); s.sendall(f'GET /v1/query/{qid}/{k} HTTP/1.1\r\nConnection: close\r\n\r\n'.encode())
    b=bytearray(1<<20); t=0
    while True:
        m=s.recv_into(b)
        if not t: out['first']=time.time(); ev.set()
        if not m: break
        t+=m
    out[k]=t
sql='select * from s.lineitem'
for codec in ('none','lz4','zstd'):
    for n in (1,4,8):
        best=None
        for rep in range(2):
            out={};ev=threading.Event();t=time.time();ths=[threading.Thread(target=drain,args=(k,f'p{os.getpid()}{codec}{n}{rep}',sql,codec,n,out,ev)) for k in range(n)]
            [x.start() for x in ths];[x.join() for x in ths];e=time.time();f=out.pop('first')
            r=(e-f,f-t,sum(out.values())); best=min(best,r) if best else r
        print(f'{codec:5} {n} streams: query {best[1]:.2f}s, transfer {best[0]:.2f}s, {best[2]/1e6:.0f} MB, {best[2]/1e6/best[0]:.0f} MB/s wire, {6e6/best[0]/1e6:.1f}M rows/s')
