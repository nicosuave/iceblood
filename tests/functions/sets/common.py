# What the sets beside this file share: a random generator, and arguments of each type. compare.py seeds it and sets CALLS.
import random,re
R=random.Random(); CALLS=[]
def q(s): return "'"+s.replace("'","''")+"'"
WORDS=['a','ab','b',',',' ','','é','日','abcab','a,b,c','/a/b.c','xyz','e\u0301','👨‍👩‍👧','\u00a0','aé','  a ','a%20b+c','41','6g','0110','YWJj','YWI=','YQ==']
def text(d=1):
    r=R.random()
    if r<.62: return R.choice(['s','s','t','u','l'])
    if r<.9: return q(R.choice(WORDS))
    if r<.93 or d==0: return 'null'
    return call('t',d-1)
def num(d=1):
    r=R.random()
    if r<.5: return R.choice(['n','n','m'])
    if r<.55: return 'w'
    if r<.95: return str(R.randrange(-4,9))
    return R.choice(['null','5000000000','-5000000000','9223372036854775807'])
def small(d=1): return R.choice(['n','m','m','3','0','2','7','-1'])
def dbl(d=1): return R.choice(['d','e','0.5','1','n','null'] if R.random()<.5 else ['d','e'])
def blob(d=1): return R.choice(['b','b','b',"encode(s)","'a\\xFF'::blob","'abc'"])
def guard(c,x): return f"case when {c} then {x} end"
def when(d=1): return R.choice(['ts','ts','ts2','day','day2','tz',"timestamp '2024-02-29 23:59:59.999999'","date '1999-12-31'",'null::timestamp'])
def date(d=1): return R.choice(['day','day2','day2',"date '2020-02-29'"])
def span(d=1): return "interval '"+R.choice(['1 day','2 weeks','10 minutes','1 hour','3 months','1 year','7 days','90 seconds','5 months','2 years'])+"'"
def deci(d=1): return R.choice(['d::decimal(9,3)','e::decimal(6,5)','d::decimal(12,1)','(w%1000000)::decimal(20,0)','2.5','-7.25','123.456','null::decimal(5,2)','-0.5','d::decimal(30,10)'])
def fill(tpl,own):
    # {x} becomes what `x` stands for, in the set of the template first.
    out='';i=0
    while i<len(tpl):
        if tpl[i]=='{' and i+2<len(tpl) and tpl[i+2]=='}':
            k=tpl[i+1]; out+=(own.get(k) or FILLS[k])(); i+=3
        else: out+=tpl[i]; i+=1
    return out.replace('\1','{').replace('\2','}')
def call(kind,d=1): return fill(*R.choice([(t,own) for k,t,own in CALLS if k==kind]))
FILLS={'t':text,'i':num,'k':small,'r':dbl,'b':blob,'o':lambda:R.choice(['ok','true','false','null::boolean']),'w':when,'D':date,'s':span,'C':deci,'p':lambda:R.choice(["'system'","'forward_slash'","'backslash'","'both_slash'","'x'","u"])}
