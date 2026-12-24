"""far.py PORT TARGET_PORT RTT_MS: a relay that adds a network's round trip to the connections to a server on this machine, which loopback
lacks: one for the TCP handshake, so with TLS 1.3 two before a request, and slow start from 10 segments. Put it in front of the nginx
of up.sh, whose certificate is for localhost with any port. Bandwidth and the store's own latency stay settings of s3sim."""
import asyncio,sys
port,target,rtt=int(sys.argv[1]),int(sys.argv[2]),float(sys.argv[3])/1e3
FIRST=14600; MOST=16<<20

async def relay(r,w,first,window):
    """Passes on what `r` gets, half a round trip later. With a `window` no more is on its way than its peer has acknowledged room for."""
    loop=asyncio.get_running_loop(); cwnd=FIRST; out=0; room=asyncio.Event(); last=0
    def acked(n):
        nonlocal cwnd,out
        out-=n; cwnd=min(cwnd+n,MOST); room.set()
    try:
        while True:
            while window and out>=cwnd: room.clear(); await room.wait()
            b=await r.read(min(cwnd-out,1<<18) if window else 1<<16)
            at=max(loop.time()+rtt/2+first,last); first=0; last=at
            if not b: loop.call_at(at,w.close); return
            loop.call_at(at,lambda b=b: None if w.is_closing() else w.write(b))
            if window: out+=len(b); loop.call_at(at+rtt/2,acked,len(b))
    except (ConnectionError,OSError): w.close()

async def serve(r,w):
    a,b=await asyncio.open_connection('127.0.0.1',target,limit=1<<20)
    await asyncio.gather(relay(r,b,rtt,False),relay(a,w,0,True))

async def main():
    async with await asyncio.start_server(serve,'127.0.0.1',port,limit=1<<20,backlog=1024) as s: await s.serve_forever()
asyncio.run(main())
