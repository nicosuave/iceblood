import sys,os; sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); from place import T
import sys,subprocess,os,shutil,json
IB=sys.argv[1]; sys.argv=sys.argv[:2]
import cases as c
bad=0; shutil.rmtree(T+'/store',ignore_errors=True)
for i,n in enumerate(['env','role chain','ec2','x denied','x nothing']):
    x=c.C[n]; port=23000+i; h=f'{c.W}/homes/ins{i}'; srv=c.serve(port,{'LIFE':'7'})
    c.home(h,port,x[1],x[2]); e=c.envof(h,port,x[0])
    try:
        for q in (f'create table t{i} (id bigint, s varchar)',f"insert into t{i} select id, s from \"s3://lake/s3/t x\"",f'insert into t{i} values (-1, null)',f'select count(*), sum(id), count(s) from t{i}'):
            r=subprocess.run([IB,'--warehouse','s3://new/w',q],env=e,capture_output=True,text=True); o=r.stdout; print(n,'|',q[:40],'|',(r.stdout+r.stderr).strip()[:300].replace('\n',' '))
        right='3000001,4499998499999,3000000' in o; bad+=right==n.startswith('x ') # the last two must be refused
    finally: srv.kill(); srv.wait()
    print(open(f'{T}/awsim.{port}').read() if os.path.exists(f'{T}/awsim.{port}') else '')
sys.exit(bool(bad))
