#!/usr/bin/env python3
"""Whether sockets left alone during decoding cost time: queries with TCP receive buffers from 256 KB to 32 MB.

usage: receive_buffers.py ICEBLOOD FOLDER [SIM] [--rounds N]

A worker doesn't receive while it decodes, so a stalled sender would show as longer times with small buffers. FOLDER has TPC-H
tables (s3://...), the store's settings come from the environment, as for iceblood. SIM is the address of an s3sim whose speeds
are set to a client's link and to a store nearby; without it the store is taken as it is. Needs root and Linux, for tcp_rmem,
which is put back at the end."""
import argparse,random,re,statistics,subprocess,urllib.request
ap=argparse.ArgumentParser(); ap.add_argument('bin'); ap.add_argument('folder'); ap.add_argument('sim',nargs='?'); ap.add_argument('--rounds',type=int,default=3); a=ap.parse_args()
KNOB='/proc/sys/net/ipv4/tcp_rmem'; WAS=open(KNOB).read(); SIZES=[256,1024,6144,32768]
LINKS={'40 ms, 22 MB/s a connection, 88 MB/s':(40000,22,88),'2 ms, 100 MB/s, 700 MB/s':(2000,100,700)} if a.sim else {'as it is':None}
ASK={'Q1':"select l_returnflag,l_linestatus,sum(l_quantity),sum(l_extendedprice),sum(l_extendedprice*(1-l_discount)),sum(l_extendedprice*(1-l_discount)*(1+l_tax)),avg(l_quantity),count(*) from lineitem where l_shipdate<=date '1998-09-02' group by all",
'Q6':"select sum(l_extendedprice*l_discount) from lineitem where l_shipdate>=date '1994-01-01' and l_shipdate<date '1995-01-01' and l_discount between 0.05 and 0.07 and l_quantity<24"}
try:
    for link,l in LINKS.items():
        if l: urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(f'{a.sim}/_sim/set?latency-us={l[0]}&jitter-us=0&conn-mbps={l[1]}&total-mbps={l[2]}',data=b'',method='POST')).read()
        print(link)
        for q,sql in ASK.items():
            took={k:[] for k in SIZES}; read=0
            for _ in range(a.rounds):
                for k in random.sample(SIZES,len(SIZES)):
                    open(KNOB,'w').write(f'4096 131072 {k*1024}'); r=subprocess.run([a.bin,'--folder',a.folder,'--stats',sql],capture_output=True,text=True); out=r.stdout+r.stderr
                    if r.returncode: raise SystemExit(out)
                    took[k].append(int(re.search(r'time_us=(\d+)',out)[1])/1000); read=int(re.search(r' bytes: (\d+)',out)[1])
            print(f'  {q}: '+', '.join(f'{k} KB {statistics.median(v):.0f} ms' for k,v in took.items())+f'; {read/1e6:.0f} MB'+(f', {read/1e3/l[2]:.0f} ms at full link speed' if l else ''),flush=True)
finally: open(KNOB,'w').write(WAS)
