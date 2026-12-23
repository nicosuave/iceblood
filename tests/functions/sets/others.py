# TRY_CAST, series, rounding, NULLIF, GREATEST and LEAST.
from .common import *
TYPES=['int','bigint','smallint','tinyint','double','decimal(9,2)','decimal(4,1)','date','timestamp','boolean','varchar','uuid','time']
def named(): return R.choice(TYPES)
def odd(d=1): return R.choice(['s','s','l',"n::varchar","d::varchar","day::varchar","left(ts::varchar,19)","ok::varchar","'12.5'","' 7 '","'1e3'","'2024-02-30'","'true'","'-0'","''","'300'","'99999999999'","id::varchar||'.5'","'12:30:00'","n||'x'"])
def number(d=2):
    r=R.random()
    if d==0 or r<.4: return R.choice(['n','m','w','n+1','m*2','d::int','5','null::int'])
    a,b=number(d-1),number(d-1)
    return R.choice([f'nullif({a},{b})',f'greatest({a},{b})',f'least({a},{b},{number(d-1)})',f'({a}%1000+{b}%1000)',f'case when {a}>{b} then {a} else {b} end',f'coalesce({a},{b})'])
def step(): return R.choice(['1','2','-1','3','-2','0','m','null','n'])
def pace(): return "interval '"+R.choice(['1 day','36 hours','1 month','-1 month','3 months','-1 day','1 year','0 days','90 minutes'])+"'"
TEMPLATES={
 't':['try_cast({Q} as {T})::varchar','try_cast({Q} as {T})::varchar','try_cast({r} as {T})::varchar','try_cast(d as decimal(5,2))::varchar','nullif({t},{t})','greatest({t},{t})','least({t},{t},{t})','greatest(left({t},1),{t})','try(cast({Q} as bigint)+1)::varchar'],
 'l':['range({A}%20)','range({A}%9,{A}%9)','range({A}%9,{A}%9,{E})','generate_series({A}%9,{A}%9,{E})','generate_series({A}%20)','range(day,day+m,interval 1 day)','generate_series(day,(day+m*20),{H})','range(ts,ts+to_days(40),{H})','generate_series(ts,ts-to_days(40),{H})',"try_cast([{Q},{Q}] as int[])","try_cast([{Q},'x'] as decimal(6,2)[])",'list_transform([1,2,null],lambda x: nullif(x+{A}%7,3))','list_transform([m,2],lambda x: greatest(x*2,{A}%9,x+n%5))'],
 'i':['{A}','{A}','{A}','round({A},{k})','round(w,-m)','round({A},-2)','len(range({A}%50,{A}%70,3))','nullif({A}+1,{A})'],
 'x':['round({r},{k})','round({r},{i})','round(d,m)','round(e*1e5,-m)','nullif(d,e)','greatest(d,e,{r})','least(d/3,e*2)','round(d,25)','round(d*1000,-m-1)'],
 'd':["round({C},{j})"],
}
FILLS={'T':named,'Q':odd,'A':number,'E':step,'H':pace,'j':lambda:R.choice(['0','1','2','-1','-2','5','-9'])}
