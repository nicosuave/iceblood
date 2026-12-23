# FILL and LTTB.
from .common import *
# Windows by keys that no two rows share, so that there is one order.
KEYS=['id','-id','id*id','id*0.37','make_timestamp(id*1728000123456789)',"date '2020-01-01'+id::int",'case when id%9>0 then id end','case when id%11>1 then id-300.5 end','case when id%7=0 then null else id/7.0::double end',"case id when 5 then 'inf'::double when 6 then '-inf'::double else id*1.0::double end"]
def over(d=1): return '('+R.choice(['','partition by id%7 ','partition by id%40 ','partition by m '])+'order by '+R.choice(KEYS)+R.choice(['',' desc',' nulls first'])+')'
def gappy(d=1): return R.choice(['case when id%{0}<{1} then {2} end'.format(R.choice([3,5,8]),R.choice([1,2,3]),x) for x in ['n','m','w//1000','id*id',"d","e",'day','day2','ts','ts2','tz','tod','(n*1.25)::decimal(9,2)','(id*1.5)::decimal(18,3)','id::decimal(30,4)*1.5','n*1000000000000000000000::decimal(38,0)']]+['n','d','e','null::bigint'])
def ends(d=1): return R.choice(['id','id*1.5','d','e','make_timestamp(id*id*86400000001)','to_timestamp(id*7)',"date '2020-01-01'+id::int",'n','case when id%5>0 then id end'])
TEMPLATES={
 'w':['fill({2}) over {3}','fill({2}) over {3}','fill({2}) over {3}','fill({2} order by id) over (partition by m)','fill({2} order by -id) over (partition by m order by d)'],
 'l':["lttb({4},{5},{6} order by id) over (partition by id%7)","lttb({4},{5},{6} order by id) over (partition by id%3)"],
}
FILLS={'2':gappy,'3':over,'4':ends,'5':lambda:R.choice(['d','e','n','m','id*id%17','case when id%4>0 then d end','id*1.1']),'6':lambda:R.choice(['2','3','4','5','10','25','200'])}
