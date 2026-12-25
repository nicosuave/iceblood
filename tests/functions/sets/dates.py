# Dates, times and moments.
from .common import *
UNITS="year quarter month week day hour minute second milliseconds microseconds decade century millennium isoyear".split()
PARTS=UNITS+"dow isodow doy yearweek era epoch julian timezone y w ms us mins hrs".split()
FORMS=['%Y-%m-%d','%d/%m/%y','%-d.%-m.%Y','%c','%x %X','%H:%M:%S.%f','%I:%M %p','%-I%p','%a %b %d %Y','%A, %B %-d','%j %Y','%-j','%U %W %V','%G-W%V-%u','%w%u','%g|%n','%z %Z','%%Y','x','%Y%m%d%H%M%S','%-y %-H %-M %-S']
def read():
    f=R.choice(['%Y-%m-%d','%d/%m/%y','%Y-%m-%d %H:%M:%S','%I:%M %p %d %b %Y','%B %-d %Y','%j %Y','%G-W%V-%u','%Y %U %w','%Y %W %w','%Y-%m-%dT%H:%M:%S.%f','%H:%M %z %Y','%Y %V','%a %Y','%G %j','%m %G %V','%n %Y','%y %W','%A %d'])
    x=R.choice(['strftime(ts2,%s)','strftime(day2,%s)','s','strftime(ts,%s)'])
    g=f if R.random()<.8 else R.choice(['%Y-%m-%d','%Y %j','%d %m %Y'])
    x=x.replace('%s',q(f.replace('%z','+0'+str(R.randrange(1,9))+R.choice(['','30',':15'])).replace('%V' if R.random()<.05 else '%q','77')))
    return x,(q(g) if R.random()<.7 else '['+q('%d %d')+','+q(g)+']')
def reading(d=1): x,f=read(); return R.choice([f'try_strptime({x},{f})']*3+[f'strptime({x},{f})',f"try_strptime(' '||{x}||'  ',{f})"])
TEMPLATES={
 'i':["date_part('{P}',{w})","extract({P} from {w})","date_diff('{U}',{w},{w})","date_diff('{U}',{D},{D})","date_sub('{U}',{w},{w})","date_sub('{U}',{D},{D})","date_diff('{U}',tz,tz)","datediff('{U}',ts,ts2)",
  'year({w})','month({w})','day({w})','quarter({w})','week({w})','weekofyear({w})','dayofweek({w})','weekday({w})','isodow({w})','dayofyear({w})','yearweek({w})','isoyear({w})','era({w})','decade({w})','century({w})','millennium({w})',
  'hour({w})','minute({w})','second({w})','millisecond({w})','microsecond({w})','nanosecond({w})','epoch_ms({w})','epoch_us({w})','epoch_ns({D})','epoch_ns(ts)','days_in_month({w})','hour(tod)','minute(tod)','second(tod)','millisecond(tod)','microsecond(tod)','epoch_us(tod)',
  "date_diff('{V}',tod,time '12:30:15.5')","date_sub('{V}',tod,time '12:30:15.5')","date_part('{V}',tod)",'day-day2',"date_part('year',cast(day as varchar)::date)"],
 'd':['epoch({w})','julian({w})',"extract(epoch from {w})",'epoch(tod)'],
 'w':["date_trunc('{U}',{w})","date_trunc('{P}',{w})",'last_day({w})','make_date(2020,abs(n)+1,m+1)','make_date(id*7-900,m+1,28)','make_date({i},{k},{k})','make_date(n)','make_time(m,n,d)','make_time(m,m,e*60)','make_timestamp(2020,m+1,m+1,m,m,e*60)','make_timestamp({i},{k},1,2,3,{r})','make_timestamp(w)','make_timestamp_ms(id*100000007)',
  'to_timestamp(d)','to_timestamp(id*12345.678)','to_timestamp({r})','epoch_ms(id*1234567890)','time_bucket({s},{w})','time_bucket({s},{D})','time_bucket({s},{w},{s})',"time_bucket({s},ts,timestamp '2001-02-03 04:05:06')",'time_bucket({s},ts,ts2)','time_bucket({s},day,day2)',
  'date_add({w},{s})',"time_bucket(interval '{B}',tz,'{Z}')","make_timestamptz(2000+m,abs(m)%12+1,abs(id)%28+1,abs(m)%24,abs(n)%60,abs(d)%60,'{Z}')","make_date(row(2000+n,m+1,id%28+1))",'{w}+{s}','{w}-{s}','day+n','{w}+to_days(3)','{w}+to_hours(5)','{w}-to_months(7)','{w}+to_seconds(1.5)','{R}','{R}','{R}'],
 't':["strftime({w},'{F}')","strftime({w},'{F}')","strftime('{F}',{w})",'dayname({w})','monthname({w})'],
}
FILLS={'R':reading,'B':lambda:R.choice(['1 day','2 weeks','5 months','1 year','6 hours','40 minutes']),'Z':lambda:R.choice(['America/New_York','Asia/Kolkata','Europe/London','UTC']),'U':lambda:R.choice(UNITS),'V':lambda:R.choice(UNITS[5:10]),'P':lambda:R.choice(PARTS),'F':lambda:R.choice(FORMS)}
