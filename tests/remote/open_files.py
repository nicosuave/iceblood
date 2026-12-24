"""open_files.py ICEBLOOD: a cold query of the table that large_metadata.py makes, over the store that up.sh starts, in processes that
may open only so many files (the hard limit, so that iceblood can't raise it). All have to answer, and the same."""
import resource,subprocess,sys
import large_metadata_time as T
bad=0; first=None
for limit in (4096,1024,256,128,64):
    for workers in ('16','64',None):
        cmd=[sys.argv[1],*(['--workers',workers] if workers else []),'--init',T.INIT,T.Q['every manifest']]
        r=subprocess.run(cmd,env=T.ENV,capture_output=True,text=True,timeout=60,preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE,(limit,limit)))
        got=r.stdout.split('time_us')[0].strip() if r.returncode==0 else r.stderr.strip()[-200:]
        first=first or got; ok=r.returncode==0 and got==first; bad+=not ok
        print(f"{limit:5} files, {workers or 'default':>7} workers: {'ok' if ok else got}",flush=True)
print(bad,'bad'); sys.exit(bad>0)
