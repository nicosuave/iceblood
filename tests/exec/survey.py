# survey.py DATA BIN [NAME...]: joins, groupings, sorts, windows and set operations over 16 million sales, 1 million customers and 200,000 items in
# local Parquet, without the data cache, against DuckDB: medians in ms and how many times faster the build is. Makes the tables in DATA unless they
# are there. All of them take about four minutes; name some to run only those.
import os, re, statistics, subprocess, sys, time
import duckdb

DATA, BIN = sys.argv[1], sys.argv[2]
QUERIES = dict(
    star3="select c.seg,i.cat,sum(s.amount),count(*) from {sale} s join {cust} c on c.id=s.cust join {item} i on i.id=s.item group by all order by all",
    star_sel="select i.brand,sum(s.amount) x from {sale} s join {item} i on i.id=s.item join {cust} c on c.id=s.cust where c.seg='S1' and i.cat='Cat 7' group by all order by x desc,1 limit 10",
    big_text_key="select c.name,sum(s.amount) x from {sale} s join {cust} c on c.id=s.cust group by all order by x desc,1 limit 10",
    left_null="select count(*),count(c.id) from {sale} s left join (from {cust} where seg='S2') c on c.id=s.cust",
    anti="select count(*) from {cust} c where not exists(select 1 from {sale} s where s.cust=c.id and s.amount>9900)",
    full_join="select count(*),sum(coalesce(a.n,0)-coalesce(b.n,0)) from (select cust,item%100 k,count(*) n from {sale} where shop<100 group by all) a full join (select cust,item%100 k,count(*) n from {sale} where shop>400 group by all) b using(cust,k)",
    two_keys="select count(*),max(n) from (select cust,shop,count(*) n from {sale} group by all)",
    three_keys="select count(*),max(a) from (select cust,shop,status,sum(amount) a from {sale} group by all)",
    text_group="select note,count(*) n from {sale} group by all order by n desc,1 limit 10",
    mix_aggs="select cust,count(*),sum(qty),avg(price),min(ts),max(amount),stddev(price) from {sale} group by all order by 2 desc,1 limit 10",
    dist_two="select shop,count(distinct cust),count(distinct item) from {sale} group by all order by 1",
    median="select shop,median(price),quantile_cont(price,0.9) from {sale} group by all order by 1",
    median_many="select count(*),sum(m) from (select item,median(qty) m from {sale} group by all)",
    mode="select shop,mode(status) from {sale} group by all order by 1",
    list_agg="select sum(len(l)) from (select cust,list(item) l from {sale} group by all)",
    str_agg="select sum(length(l)) from (select cust,string_agg(status,',') l from {sale} group by all)",
    arg_max="select count(*),max(a) from (select cust,arg_max(amount,ts) a from {sale} group by all)",
    rollup="select shop,status,qty,sum(amount) from {sale} group by rollup(shop,status,qty) order by all limit 20",
    cube="select count(*) from (select shop,status,qty,sum(amount) from {sale} group by cube(shop,status,qty))",
    top_n="select * from {sale} order by price desc,id limit 10",
    top_offset="select id,price from {sale} order by price,id limit 10 offset 100000",
    sort_all="select sum(x) from (select id*row_number() over(order by price,id)%7 x from {sale})",
    sort_text="select max(r) from (select row_number() over(order by note,id) r from {sale})",
    rank_part="select count(*) from (select cust,row_number() over(partition by cust order by amount desc,id) r from {sale}) where r<=3",
    lag_part="select sum(x) from (select amount-lag(amount) over(partition by cust order by ts,id) x from {sale})",
    running="select max(x) from (select sum(amount) over(partition by shop order by ts,id) x from {sale})",
    moving="select max(x) from (select avg(price) over(partition by shop order by id rows 20 preceding) x from {sale})",
    share="select count(*) from (select amount/sum(amount) over(partition by cust,day) x from {sale}) where x>0.99",
    distinct_rows="select count(*) from (select distinct cust,item from {sale})",
    union_d="select count(*) from (select cust from {sale} where qty=1 union select id from {cust} where seg='S3')",
    intersect="select count(*) from (select cust,shop from {sale} where qty<4 intersect select cust,shop from {sale} where qty>7)",
    except_="select count(*) from (select cust,shop from {sale} where qty<4 except select cust,shop from {sale} where qty>7)",
    self_join="select count(*) from {sale} a join {sale} b on a.cust=b.cust and a.day=b.day and a.id<b.id",
    expr_join="select count(*),sum(b.n) from {sale} a join (select ref,count(*) n from {sale} where shop=3 group by ref) b on a.ref=b.ref",
    range_join="select count(*) from (from {sale} where shop=1) s join (select distinct day d from {sale} where shop=2) x on s.day between x.d-3 and x.d",
    asof="select sum(b.amount) from (from {sale} where shop<50) a asof join (from {sale} where shop>=450) b on a.item=b.item and a.ts>=b.ts",
    corr="select count(*) from {sale} s where amount>(select 1.9*avg(amount) from {sale} t where t.item=s.item)",
    month="select date_trunc('month',ts) m,status,count(*),sum(amount*qty) from {sale} group by all order by all",
    having="select cust,sum(amount) x from {sale} group by cust having count(*)>35 order by x desc limit 5",
    null_key="select ref,count(*) n,sum(price) from {sale} group by all order by n desc,1 limit 5",
    dist_on="select sum(amount) from (select distinct on(cust) cust,amount from {sale} order by cust,ts desc,id)",
    payload="select max(note),max(name),max(city),sum(amount) from (select s.note,c.name,c.city,s.amount from {sale} s join {cust} c on c.id=s.cust where s.qty>2)",
    chain4="select c.seg,i.brand,sum(s.amount*i.cost) x from {sale} s join {cust} c on c.id=s.cust join {item} i on i.id=s.item join (select shop,avg(price) p from {sale} group by shop) h on h.shop=s.shop where s.price>h.p group by all order by x desc limit 20",
    skew="select count(*),sum(b.n) from (select case when id%3=0 then 7 else cust end k from {sale}) a join (select cust k,count(*) n from {sale} group by cust) b using(k)",
    skew_grp="select k,sum(amount) x,count(distinct item) from (select case when id%3=0 then 7 else cust end k,amount,item from {sale}) group by k order by x desc limit 5",
    text_join="select count(*),sum(s.qty) from {sale} s join (select distinct note from {sale} where qty=3) n on n.note=s.note",
    text_semi="select count(*) from {sale} where note in (select note from {sale} where shop=9)",
    name_group="select c.city,c.seg,count(distinct s.item),sum(s.amount) from {sale} s join {cust} c on c.id=s.cust group by all order by 4 desc limit 10",
    grp_grp="select n,count(*) from (select cust,count(*) n from {sale} group by cust) group by n order by n",
    filt_aggs="select shop,count(*) filter(status='paid'),sum(amount) filter(qty>5),sum(case when status='lost' then amount else 0 end) from {sale} group by shop order by shop",
    case_key="select case when price<100 then 'low' when price<5000 then 'mid' else 'high' end b,extract(month from day) m,avg(amount) from {sale} group by all order by all",
    date_join="select count(*),sum(s.qty) from {sale} s join {cust} c on c.since+1000=s.day and c.seg='S2' and c.id<1000",
    or_join="select count(*) from {item} i join (from {sale} where shop=5) s on s.item=i.id or s.cust=i.id",
    expr_grp="select cust%1000 a,item//1000 b,count(*) n from {sale} group by all order by n desc,a,b limit 5",
    dec_group="select amount,count(*) n from {sale} group by all order by n desc,1 limit 5",
    dbl_group="select price,count(*) n from {sale} group by all order by n desc,1 limit 5",
    day_item="select day,item,sum(qty) q from {sale} group by all order by q desc,day,item limit 5",
    grouping_sets="select shop,item,status,sum(qty) from {sale} group by grouping sets((shop,status),(item),()) order by all limit 5",
    topn_part="select * from (select shop,id,price,row_number() over(partition by shop order by price desc,id) r from {sale}) where r<=5 order by all",
    ntile="select t,count(*),min(price) from (select price,ntile(100) over(order by price) t from {sale}) group by t order by t",
    pct="select max(p) from (select percent_rank() over(partition by shop order by amount) p from {sale})",
    first_last="select sum(f),sum(l) from (select first_value(qty) over w f,last_value(qty) over(partition by cust order by ts,id rows between unbounded preceding and unbounded following) l from {sale} window w as (partition by cust order by ts,id))",
    range_win="select max(s) from (select sum(amount) over(partition by shop order by ts range between interval 1 hour preceding and current row) s from {sale})",
    sort_out="select sum(length(note)) from (select note,ts from {sale} order by ts desc,id limit 2000000)",
    sort_desc_text="select max(l) from (select lag(status) over(order by status,note desc,id) l from {sale})",
    cume="select sum(c) from (select count(*) over(order by day) c from {sale})",
    dist_text="select count(distinct note),count(distinct cust) from {sale}",
    dist_filter="select status,count(distinct cust) filter(qty>5),count(distinct item) from {sale} group by all order by 1",
    approx="select shop,approx_count_distinct(cust) from {sale} group by all order by 1 limit 3",
    any_exists="select count(*) from {cust} c where exists(select 1 from {sale} s where s.cust=c.id and s.day>c.since+1800) and not exists(select 1 from {sale} s where s.cust=c.id and s.shop=3)",
    left_count="select n,count(*) from (select c.id,count(s.id) n from {cust} c left join (from {sale} where qty=1) s on s.cust=c.id group by c.id) group by n order by n",
    inner_dup="select count(*) from (from {sale} where shop<25) a join (from {sale} where shop>=475) b on a.item=b.item",
    last_status="select status,count(*) from (select cust,arg_max(status,ts) status from {sale} group by cust) group by 1 order by 1",
    few_and_many="select a.shop,n,m from (select shop,count(*) n,sum(qty) s from {sale} group by shop) a join (select item,sum(qty) m from {sale} where qty>4 group by item) b on a.shop=b.item",
    unnest="select count(*),sum(x) from (select unnest([qty,qty*2,cust]) x from {sale})",
    pivotish="select cust,max(amount) filter(status='open') a,max(amount) filter(status='paid') b,max(amount) filter(status='sent') c from {sale} group by cust order by a desc nulls last,cust limit 5",
    hist="select width_bucket_ from (select (price/500)::int width_bucket_,count(*) n from {sale} group by all) order by 1",
    first_buy="select date_trunc('month',f) m,count(*) from (select cust,min(day) f from {sale} group by cust) group by 1 order by 1",
    retention="select x.day-f.f d,count(distinct x.cust) n from {sale} x join (select cust,min(day) f from {sale} group by cust) f using(cust) where x.day-f.f<=30 group by 1 order by 1",
    ratio_join="select a.day,n,m from (select day,count(distinct cust) n from {sale} where status='open' group by day) a left join (select day,count(distinct cust) m from {sale} where status='paid' group by day) b using(day) order by 1",
    dedupe="select shop,sum(amount) from (select *,row_number() over(partition by cust,day order by ts desc) r from {sale} where shop<100) where r=1 group by shop order by 1",
    above_avg="select count(*) from {sale} x join (select item,avg(price) p from {sale} group by item) a using(item) where x.price>2*a.p",
    daily_seg="select x.day,seg,count(*),sum(amount) from {sale} x join {cust} c on c.id=x.cust group by all order by 1,2",
    city_top="select * from (select city,item,sum(qty) q,rank() over(partition by city order by sum(qty) desc) r from {sale} x join {cust} c on c.id=x.cust group by city,item) where r<=3 order by 1,4,2",
    cust_flags="select count(*),count_if(a>0 and b=0) from (select cust,count(*) filter(status='open') a,count(*) filter(status='paid') b from {sale} group by cust)",
    funnel="select count(*),count(b),count(d) from (select cust,min(ts) a from {sale} where status='open' group by cust) x left join (select cust cb,min(ts) b from {sale} where status='paid' group by cust) y on cb=cust and b>a left join (select cust cd,min(ts) d from {sale} where status='sent' group by cust) z on cd=cust and d>b",
    text_two="select status,note,count(*) from {sale} group by all order by 3 desc,1,2 limit 10",
    mon_item="select date_trunc('month',day) m,item,sum(amount) from {sale} group by all order by 3 desc limit 10",
    hours="select date_trunc('hour',ts) h,count(*),count(distinct cust) from {sale} group by 1 order by 1",
    prev_gap="select avg(g) from (select epoch(ts)-epoch(lag(ts) over(partition by cust order by ts)) g from {sale})",
    pct_item="select shop,approx_quantile(price,0.9) from {sale} group by shop order by 1",
    med_seg="select seg,median(amount) from {sale} x join {cust} c on c.id=x.cust group by seg order by 1",
    anti_day="select count(*) from {cust} c where not exists(select 1 from {sale} s where s.cust=c.id and s.day>=date '2024-06-01')",
    prev_month="with m as (select date_trunc('month',day) m,shop,sum(amount) a from {sale} group by all) select x.m,x.shop,x.a-y.a from m x left join m y on y.shop=x.shop and y.m=x.m-interval 1 month order by 1,2",
    distinct_pairs="select count(*) from (select distinct cust,shop from {sale})",
    case_sum="select shop,sum(case when status='open' then amount else 0 end),sum(case when status='paid' then amount else 0 end),count(distinct case when status='sent' then cust end) from {sale} group by shop order by 1",
    like_cnt="select status,count(*) from {sale} where note like '%a1%' group by status order by 1",
    max_row="select x.* from {sale} x join (select shop,max(ts) t from {sale} group by shop) m on m.shop=x.shop and m.t=x.ts order by x.id limit 20",
    top_cust="select c.name,sum(amount) a from {sale} x join {cust} c on c.id=x.cust group by c.name order by a desc limit 20",
    two_level="select n,count(*) from (select cust,count(distinct shop) n from {sale} group by cust) group by n order by n",
    in_sub="select count(*),sum(amount) from {sale} where cust in (select id from {cust} where seg='A') and item not in (select item from {sale} where qty=10 and shop=7)",
    sessions="select count(*) from (select cust,ts,case when epoch(ts)-epoch(lag(ts) over(partition by cust order by ts))>86400 then 1 else 0 end x from {sale}) where x=1",
    group_date3="select year(day),month(day),shop,count(*) from {sale} group by all order by 1,2,3",
    text_len="select length(note),count(*),min(note) from {sale} group by 1 order by 1",
)

con = duckdb.connect()
con.execute('set threads = 4; set enable_progress_bar = false; set parquet_metadata_cache = true')
if not os.path.exists(f'{DATA}/item.parquet'):
    os.makedirs(DATA, exist_ok=True)
    con.execute(f"""copy (select i id,(hash(i,1)%1000000)::int cust,(hash(i,2)%200000)::int item,(hash(i,3)%500)::int shop,
      date '2024-01-01'+(i*730//16000000)::int as day, timestamp '2024-01-01'+to_seconds((i*3.94)::bigint) ts,(1+hash(i,4)%10)::int qty,
      (hash(i,5)%1000000)/100.0::double price,((hash(i,6)%1000000)/100)::decimal(12,2) amount,
      ['open','paid','sent','returned','lost'][1+(hash(i,7)%5)::int] status,'order '||(hash(i,8)%3000000) note, case when hash(i,9)%10<3 then null else (hash(i,10)%100000)::int end ref
      from range(16000000) r(i)) to '{DATA}/sale.parquet' (format parquet, compression zstd, row_group_size 250000)""")
    con.execute(f"copy (select i::int id,'Customer '||i as name,'City '||(hash(i,1)%1000) city,'S'||(hash(i,2)%6) seg, date '2020-01-01'+(hash(i,3)%1500)::int since from range(1000000) r(i)) to '{DATA}/cust.parquet' (format parquet, compression zstd, row_group_size 250000)")
    con.execute(f"copy (select i::int id,'Brand '||(hash(i,1)%2000) brand,'Cat '||(hash(i,2)%40) cat,((hash(i,3)%10000)/100)::decimal(8,2) cost from range(200000) r(i)) to '{DATA}/item.parquet' (format parquet, compression zstd, row_group_size 250000)")

tables = {t: f"'{DATA}/{t}.parquet'" for t in ('sale', 'cust', 'item')}
print(f"{'':15}{BIN.split('/')[-1]:>9}{'DuckDB':>9}{'ratio':>8}")
for name in sys.argv[3:] or QUERIES:
    q = QUERIES[name].format(**tables)
    p = subprocess.run([BIN, '--no-init', '--workers', '4', '--cache-memory', '0', '--repeat', '4', q], capture_output=True, text=True)
    ours = [int(x) / 1000 for x in re.findall(r'time_us=(\d+)', p.stdout + p.stderr)]
    if len(ours) < 2:
        print(name, p.stderr[:200])
        continue
    theirs = []
    for _ in range(4):
        t = time.time()
        con.execute(q).fetchall()
        theirs.append((time.time() - t) * 1000)
    a, b = statistics.median(ours[1:]), statistics.median(theirs[1:])
    print(f'{name:15}{a:9.0f}{b:9.0f}{b / a:8.2f}', flush=True)
