# s3time.py BIN S3SIM [LATENCY_US CONN_MBPS TOTAL_MBPS]: six searches and six rankings over the table of s3.py on simulated S3, without
# and with an index, the rankings also after a delete of every 50th row, and after one of 100,000 rows by their ids (equality deletes), three runs each in a process of its own, so nothing is cached. Bytes and requests are those
# that the store counted, metadata and index included.
import json,os,re,subprocess,sys,tempfile,time,urllib.request
B,S=sys.argv[1:3]; lat,conn,total=sys.argv[3:6] if len(sys.argv)>5 else ('20000','90','1000')
D=os.path.join(tempfile.gettempdir(),'hns3'); m=D+'/hn/hn/metadata/'; P='9133'; U=f'http://127.0.0.1:{P}'
env=dict(os.environ,AWS_ENDPOINT_URL=U,AWS_ACCESS_KEY_ID='a',AWS_SECRET_ACCESS_KEY='b',AWS_REGION='us-east-1')
sim=subprocess.Popen([S,'--port',P,D],stdout=subprocess.DEVNULL); time.sleep(1)
def ask(x,data=None): return urllib.request.urlopen(urllib.request.Request(U+'/_sim/'+x,data=data)).read()
def run(sql,*o):
    ask('reset',b''); t=time.time(); r=subprocess.run([B,'--folder','s3://hn',*o,sql],capture_output=True,text=True,env=env); t=time.time()-t
    if r.returncode: raise SystemExit(r.stderr)
    return t,r.stdout,json.loads(ask('stats'))
try:
    if not os.path.exists(m+'v2.metadata.json'):
        # Remove that file and the Puffin file to have the index made again.
        open(m+'version-hint.text','w').write('1'); t,_,_=run('create index on hn using text (text)'); print(f'index made in {t:.1f} s, without delays')
    if not os.path.exists(m+'v3.metadata.json'):
        open(m+'version-hint.text','w').write('2'); run('delete from hn where id % 50 = 7')
    if not os.path.exists(m+'v4.metadata.json'):
        open(m+'version-hint.text','w').write('3'); subprocess.run([sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)),'keys.py'),B,D+'/hn','hn','100000','s3://hn'],check=True,env=env)
    print('index:',round(sum(os.path.getsize(m+f) for f in os.listdir(m) if f.endswith('.puffin'))/1e6),'MB')
    ask(f'set?latency-us={lat}&conn-mbps={conn}&total-mbps={total}',b'')
    T="id, bm25(text, '{0}') r from hn"; L=' order by r desc nulls last limit 10'
    for q in ["hasToken(text, 'clickhouse')","hasAllTokens(text, 'postgres vacuum')","hasPhrase(text, 'garbage collector')","hasToken(text, 'python')","hasToken(text, 'the')","hasToken(text, 'zzzznever')",T.format('garbage collector')+L,T.format('garbage collector')+" where hasAnyTokens(text, 'garbage collector')"+L,T.format('the best database')+L,T.format('the best database')+' where text is not null'+L,T.format('the best database')+' where id > 20000000'+L,'substring(text, 1, 9) t, '+T.format('the best database')+L]:
        for v in '1234' if 'bm25' in q else '12':
            open(m+'version-hint.text','w').write(v); x=[run(f'select {q}' if 'bm25' in q else f'select count(*), max(id) from hn where {q}') for _ in range(3)]
            s=x[-1][2]; print(q,{'1':'scan ','2':'index','3':'index and deletes','4':'index and both kinds of deletes'}[v],x[0][1].split('\n')[1],[round(t*1000) for t,_,_ in x],'ms,',round(s['bytes']/1e6,1),'MB,',s['gets']+s['heads']+s['lists'],'requests')
finally: open(m+'version-hint.text','w').write('2') if os.path.exists(m+'v2.metadata.json') else None; sim.kill()
