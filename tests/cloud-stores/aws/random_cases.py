"""random_cases.py IB N SEED: random mixtures of settings, iceblood against boto3."""
import sys,os; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from place import T
import sys,random,json,os,time,subprocess,concurrent.futures as cf
IB,N,SEED=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); sys.argv=sys.argv[:2]
import cases as c
def make(r):
    env={}
    if r.random()<.12: env|=c.EA('A')
    if r.random()<.2: env|=c.WEB
    if r.random()<.25: env|=c.BOX
    if r.random()<.4: env|=c.IM
    else: env['AWS_EC2_METADATA_DISABLED']='true'
    if r.random()<.6: env['AWS_PROFILE']=r.choice(['default','a','b'])
    conf=cred=''
    for p in ('default','a','b'):
        if r.random()<.15: continue
        t=''; pick=lambda q:r.random()<q
        if pick(.2): t+=c.A(r.choice('BC'))
        if pick(.5):
            t+=f'role_arn = {c.R}{p}\n'; k=r.random()
            if k<.6: t+=f'source_profile = {r.choice(["default","a","b","b"])}\n'
            elif k<.8: t+=f'credential_source = {r.choice(["Environment","Ec2InstanceMetadata","EcsContainer"])}\n'
            if k>.75 or k<.08: t+='web_identity_token_file = @H/web\n'
        if pick(.2): t+=c.S+r.choice([c.SU,'sso_session = s\n'])
        if pick(.2): t+=c.PROC
        if t or pick(.5): conf+=f'[{"" if p=="default" else "profile "}{p}]\noutput=json\n{t}'
        if pick(.3): cred+=f'[{p}]\n{c.A(r.choice("DE"))}'
    conf+='[sso-session s]\n'+c.SU
    return env,conf,cred
def one(i):
    r=random.Random(SEED*10007+i); env,conf,cred=make(r); port=22000+i%2000; h=f'{c.W}/homes/r{i}'; srv=c.serve(port)
    try:
        c.home(h,port,conf,cred,'fresh legacy' if 'sso_start_url' in conf.split('[sso-session')[0] else 'fresh')
        if 'sso_start_url' in conf.split('[sso-session')[0]:
            x=json.load(open(next(os.scandir(h+'/.aws/sso/cache')))); json.dump(x,open(h+'/.aws/sso/cache/a0f1490a20d0211c997b44bc357e1972deab8ae3.json','w'))
        e=c.envof(h,port,env); b=c.boto(e,port); srv.kill(); srv.wait(); os.path.exists(f'{T}/awsim.{port}') and os.remove(f'{T}/awsim.{port}'); srv=c.serve(port)
        q=subprocess.run([IB,'--warehouse','s3://lake/s3','select count(*) from "t x"'],env=e,capture_output=True,text=True,timeout=60); o=q.stdout+q.stderr
        n=json.load(open(f'{T}/awsim.{port}')) if os.path.exists(f'{T}/awsim.{port}') else {}; who=[k[3:] for k in n if k.startswith('s3 ')]
        mine=who[0] if '3000000' in o and len(who)==1 else '!'+o.strip()[:300]
        same=mine==b or (b.startswith('!ProfileNotFound') and mine=='staticA' and 'AWS_ACCESS_KEY_ID' in env) or (mine[0]=='!' and b[0]=='!')
        return same,b,mine,i,env,conf,cred
    finally:
        srv.kill(); srv.wait()
        import shutil; shutil.rmtree(h,ignore_errors=True)
if __name__=='__main__':
    kinds={}; bad=0
    with cf.ThreadPoolExecutor(4) as ex:
        for same,b,mine,i,env,conf,cred in ex.map(one,range(N)):
            k=b if b[0]!='!' else b.split()[0]; kinds[k]=kinds.get(k,0)+1
            if not same:
                bad+=1
                if bad<=8: print(f'--- DIFF {i}\nboto3 {b}\niceblood {mine}\n{ {k:v for k,v in env.items()} }\n{conf}\n{cred}')
    print('cases',N,'different',bad); print(json.dumps(kinds))
    sys.exit(bool(bad))
