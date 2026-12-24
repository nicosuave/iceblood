"""descriptor_table.py ICEBLOOD [DRIVER]: whether the command, the server and the ADBC driver grow the kernel's descriptor table in one step, before they
have threads. First the bare effect: opens that took over 1 ms, with four idle threads, as the table grows by itself and after one large step. Linux only."""
import ctypes,fcntl,os,socket,subprocess,sys,tempfile,threading,time
BARE="""
import fcntl,os,sys,threading,time
if sys.argv[1]=='grown': os.close(fcntl.fcntl(0,fcntl.F_DUPFD,1023))
e=threading.Event(); [threading.Thread(target=e.wait,daemon=True).start() for _ in range(4)]; slow=[]
for _ in range(600):
    t=time.perf_counter(); f=os.open('/dev/null',0); t=(time.perf_counter()-t)*1e3
    if t>1: slow.append(f'{f}: {t:.0f} ms')
print(', '.join(slow) or 'none')
"""
DRIVER="""
import ctypes,sys
d=(ctypes.c_uint64*64)(); e=(ctypes.c_uint64*32)()
if ctypes.CDLL(sys.argv[1]).AdbcDriverInit(1001000,d,e): sys.exit('the driver did not load')
print(open('/proc/self/status').read())
"""
bad=0
def check(name,ok,said=''):
    global bad; bad+=not ok; print('ok ' if ok else 'BAD',name,said,flush=True)
def facts(text): return {k:int(v.split()[0]) for k,v in (l.split(':',1) for l in text.splitlines() if ':' in l) if k in('FDSize','Threads')}
def status(pid): return facts(open(f'/proc/{pid}/status').read())
if __name__=='__main__':
    binary=os.path.abspath(sys.argv[1]); home=tempfile.mkdtemp(); env={'PATH':'/usr/bin','HOME':home,'ICEBLOOD_TOKEN':'a-token-for-this-test-only'}
    for how in 'as it comes','grown': print(f'slow opens, table {how}:',subprocess.run([sys.executable,'-c',BARE,how],stdin=subprocess.DEVNULL,capture_output=True,text=True,check=True).stdout.strip())
    # A store that takes the connection and never answers holds the command in the middle of its query.
    s=socket.create_server(('127.0.0.1',0)); s.settimeout(20)
    p=subprocess.Popen([binary,'--no-init',f"select count(*) from read_parquet('http://127.0.0.1:{s.getsockname()[1]}/a.parquet')"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    c=s.accept()[0]; f=status(p.pid); p.kill(); p.wait(); check('command',f['FDSize']>=1024,f)
    p=subprocess.Popen([binary,'serve','--listen','127.0.0.1:0'],env=env,stderr=subprocess.PIPE,text=True)
    said=p.stderr.readline(); f=status(p.pid); most=int(next(l.split()[3] for l in open(f'/proc/{p.pid}/limits') if l.startswith('Max open files')))
    engines=[int(x) for x in subprocess.run(['pgrep','-P',str(p.pid)],capture_output=True,text=True).stdout.split()]
    check('server',f['FDSize']>=min(most,10240),(said.strip(),f)); check('its engines',bool(engines) and all(status(e)['FDSize']>=min(most,10240) for e in engines),[status(e) for e in engines])
    p.terminate(); p.wait()
    # The table is made before any thread: strace shows the order.
    if subprocess.run(['which','strace'],capture_output=True).returncode==0:
        log=home+'/log'; subprocess.run(['strace','-f','-o',log,'-e','trace=fcntl,clone,clone3',binary,'--no-init','select 1 as n'],env=env,stdout=subprocess.DEVNULL,check=True)
        lines=open(log).read().splitlines(); grown=[i for i,l in enumerate(lines) if 'F_DUPFD_CLOEXEC, 1023' in l]; threads=[i for i,l in enumerate(lines) if 'clone' in l]
        check('before the first thread',bool(grown) and (not threads or grown[0]<threads[0]))
    if len(sys.argv)>2:
        f=facts(subprocess.run([sys.executable,'-c',DRIVER,os.path.abspath(sys.argv[2])],capture_output=True,text=True,check=True).stdout); check('driver',f['FDSize']>=256,f)
    print(bad,'bad'); sys.exit(bool(bad))
