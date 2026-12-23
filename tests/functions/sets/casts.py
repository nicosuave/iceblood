# Text cast to nested types: what the type looks like as text, with some of it broken.
from .common import *
def shape(d=2):
    r=R.random()
    if d==0 or r<.45: return R.choice(['int','varchar','varchar','double','date','boolean'])
    if r<.7: return shape(d-1)+'[]'
    if r<.88: return 'struct('+','.join(n+' '+shape(d-1) for n in R.sample(['a','b','"c d"'],R.randrange(1,4)))+')'
    return f"map({R.choice(['int','varchar'])},{shape(d-1)})"
def blank(): return R.choice(['','','',' ','  '])
def looks(t):
    if R.random()<.08: return R.choice(['null','NULL','"null"','x','','[]','{}','()'])
    if t.endswith('[]'): return '['+','.join(blank()+looks(t[:-2])+blank() for _ in range(R.randrange(0,4)))+']'
    if t.startswith('struct('):
        fs=[];d=0;one=''
        for c in t[7:-1]+',':
            if c==',' and d==0: fs.append(one); one=''; continue
            d+={'(':1,')':-1}.get(c,0); one+=c
        fs=[(f[:5],f[6:]) if f[0]=='"' else (f[0],f[2:]) for f in fs]
        if R.random()<.2: return '('+','.join(blank()+looks(k) for n,k in fs)+R.choice(['','',','])+')'
        if R.random()<.3: R.shuffle(fs)
        if R.random()<.1: fs.pop()
        return '{'+','.join(blank()+R.choice([n,n,n.strip('"'),"'"+n.strip('"')+"'"])+blank()+':'+blank()+looks(k)+blank() for n,k in fs)+'}'
    if t.startswith('map('):
        k,v=t[4:-1].split(',',1); return '{'+','.join(blank()+looks(k)+blank()+'='+blank()+looks(v)+blank() for _ in range(R.randrange(0,3)))+'}'
    return {'int':lambda:str(R.randrange(-5,99)),'double':lambda:R.choice(['1.5','-2','1e3']),'date':lambda:R.choice(['2024-02-29','"2020-01-01 "']),'boolean':lambda:R.choice(['true','f','1']),
        'varchar':lambda:R.choice(['a','b c','"a,b"',"'x y'",r'"q\"r"','é日',r'a\b',r'"\\"','{x}','[y, z]','(p)','"[u"',r"it\'s",'a"b"c','k=v','m:n',"''",r'\"'])}[t]()
def cast(d=1):
    t=shape(); s=looks(t)
    if R.random()<.3 and s: i=R.randrange(len(s)); s=s[:i]+R.choice(['','[',']','{','}','(',')',',',':','=','"',"'",'\\',' '])+s[i+R.randrange(2):]
    e=q(s)
    if R.random()<.3 and 'a' in s: e=f"replace({e},'a',coalesce({R.choice(['s','t','n::varchar'])},'a'))"
    return f"try_cast({e} as {t})" if R.random()<.6 else f"({e})::{t}"
TEMPLATES={'z':['{!}'],'t':['({!})::varchar']}
FILLS={'!':cast}
