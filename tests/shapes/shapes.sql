-- One operator per query, as analysts and dbt models write them. `name: query`, with {e} events, {u} users, {p} prices, {r} ranges.
trunc hour: select date_trunc('hour', ts) h, count(*), sum(amount) from {e} group by 1
trunc month and text: select date_trunc('month', ts) h, event, count(*) from {e} group by 1, 2
trunc day in time zone: select date_trunc('day', tz at time zone 'America/New_York') d, count(*) from {e} group by 1
date text by strftime: select strftime(ts, '%Y-%m-%d') d, count(*) from {e} group by 1
extract hour and dow: select extract(dow from ts), extract(hour from ts), count(*) from {e} group by 1, 2
extract in time zone: select extract(hour from tz at time zone 'America/Los_Angeles') h, count(*) from {e} group by 1
date_diff by days: select date_diff('day', ts, timestamp '2026-06-01') d, count(*) from {e} group by 1
sessionize with lag: select count(*), sum(s) from (select user_id, sum(new) over (partition by user_id order by ts, id) s from (select id, user_id, ts, case when ts - lag(ts) over (partition by user_id order by ts, id) > interval 30 minute then 1 else 0 end new from {e}))
lag in days: select max(d) from (select date_diff('day', lag(ts) over (partition by user_id order by ts, id), ts) d from {e})
first and last value: select count(distinct f), count(distinct l) from (select first_value(event) over w f, last_value(event) over (partition by user_id order by ts, id rows between unbounded preceding and unbounded following) l from {e} window w as (partition by user_id order by ts, id))
first and last by key: select max(f), max(l) from (select user_id, arg_min(event, ts) f, arg_max(event, ts) l from {e} group by 1)
latest row by key: select count(*), max(url), sum(amount) from (select * from {e} qualify row_number() over (partition by user_id order by ts desc, id) = 1)
top 3 by key: select count(*), sum(amount) from (select amount, row_number() over (partition by user_id order by amount desc, id) r from {e}) where r <= 3
rank by country: select sum(r) from (select rank() over (partition by country order by amount desc) r from {e})
distinct on: select count(*), max(event) from (select distinct on (user_id) user_id, event, ts from {e} order by user_id, ts desc, id)
ntile: select sum(n) from (select ntile(100) over (order by score) n from {e})
percent_rank by key: select sum(r) from (select percent_rank() over (partition by event order by score) r from {e})
moving average 7 rows: select max(a) from (select avg(amount) over (partition by user_id order by ts, id rows between 6 preceding and current row) a from {e})
moving sum of a day: select max(a) from (select sum(amount) over (partition by user_id order by ts range between interval 1 day preceding and current row) a from {e})
moving max 100 rows: select sum(a) from (select max(amount) over (partition by country order by ts, id rows between 99 preceding and current row) a from {e})
running total: select max(a) from (select sum(price) over (order by ts, id) a from {e})
share of total: select max(a) from (select amount * 1.0 / sum(amount) over (partition by user_id) a from {e})
pivot with filter: select user_id % 1000 k, count(*) filter (where event = 'event_01') a, count(*) filter (where event = 'event_02') b, sum(amount) filter (where event = 'event_03') c, sum(amount) filter (where event = 'event_04') d, max(ts) filter (where event = 'event_05') e, max(ts) filter (where event = 'event_06') f from {e} group by 1
max of case by user: select sum(a), sum(b), max(c) from (select user_id, max(case when event = 'event_01' then 1 else 0 end) a, max(case when event = 'event_02' then 1 else 0 end) b, min(case when event = 'event_03' then ts end) c from {e} group by 1)
approx quantile: select event, approx_quantile(score, 0.95) from {e} group by 1
exact quantiles: select event, quantile_cont(score, [0.25, 0.5, 0.75]) from {e} group by 1
median by many keys: select sum(m) from (select user_id, median(amount) m from {e} group by 1)
mode by key: select country, mode(event) from {e} group by 1
approx count distinct: select event, approx_count_distinct(user_id) from {e} group by 1
count distinct by day: select ts::date d, count(distinct user_id) from {e} group by 1
stddev and corr: select country, stddev(score), corr(score, amount) from {e} group by 1
any_value of texts: select count(*), max(u) from (select user_id, any_value(url) u, any_value(event) from {e} group by 1)
bool_or and bit_or: select user_id % 5000 k, bool_or(amount > 998), bit_or(amount) from {e} group by 1
lower and trim: select max(lower(url)), count(distinct trim(upper(event))) from {e}
split_part: select split_part(url, '/', 4) p, count(*) from {e} group by 1
substring and concat: select substring(url, 9, 6) || '-' || country::varchar k, count(*) from {e} group by 1
replace and length: select sum(length(replace(url, 'example', 'x'))) from {e}
like in the middle: select count(*) from {e} where url like '%/p/12%id=7%'
ilike: select count(*) from {e} where url ilike '%EXAMPLE.COM/P/99%'
regexp_extract: select regexp_extract(url, 'id=([0-9]+)', 1) k, count(*) from {e} group by 1 order by 2 desc, 1 limit 10
regexp_replace: select sum(length(regexp_replace(url, '[0-9]+', '#', 'g'))) from {e}
regexp_matches: select count(*) from {e} where regexp_matches(url, '/p/[0-9]{2}\?id=9')
md5: select max(md5(user_id::varchar)) from {e}
json text field: select json_extract_string(props, '$.plan') k, count(*) from {e} group by 1
json numbers: select sum((props->>'$.n')::bigint), max((props->>'$.nested.x')::double) from {e}
json three fields: select props->>'plan' a, props->>'os' b, avg((props->>'n')::int) from {e} group by 1, 2
unnest a list: select t, count(*) from (select unnest(tags) t from {e}) group by 1
unnest a split text: select t, count(*) from (select unnest(string_split(path, '>')) t from {e}) group by 1
list_contains: select count(*) from {e} where list_contains(tags, 'tag_3')
list of rows by key: select sum(len(l)) from (select user_id, list(event order by ts) l from {e} group by 1)
string_agg by key: select max(length(l)) from (select user_id, string_agg(distinct event, ',') l from {e} group by 1)
list_transform: select sum(list_sum(list_transform(nums, lambda x: x * 2 + 1))) from {e}
array_agg of structs: select sum(len(l)) from (select user_id, list({'e': event, 'a': amount}) l from {e} group by 1)
asof join: select count(*), sum(p.price) from {e} e asof join {p} p on e.country = p.country and e.ts >= p.ts
range join: select count(*), sum(r.id) from {e} e join {r} r on e.ts >= r.lo and e.ts < r.hi
range join with key: select count(*), sum(r.id) from {e} e join {r} r on e.country = r.country and e.ts between r.lo and r.hi
inner join and group: select plan, count(*), sum(amount) from {e} join {u} using (user_id) group by 1
left join many columns: select max(email), max(plan), max(signup), count(*) from {e} left join {u} using (user_id)
anti join: select count(*) from {e} e where not exists (select 1 from {u} u where u.user_id = e.user_id and u.plan = 'plan_1')
not in: select count(*) from {e} where user_id not in (select user_id from {u} where plan <> 'plan_1')
self join by day: select count(*) from (select distinct user_id, ts::date d from {e}) a join (select distinct user_id, ts::date d from {e}) b on a.user_id = b.user_id and b.d = a.d + 1
text key join: select count(*), max(plan) from {e} e join (select 'user' || user_id || '@x.io' email, plan from {u}) u on 'user' || e.user_id || '@x.io' = u.email
rollup: select event, country, sum(amount) from {e} group by rollup (event, country)
grouping sets: select event, country, ts::date, count(*) from {e} group by grouping sets ((event), (country), (ts::date), ())
distinct rows: select count(*) from (select distinct user_id, event, country from {e})
union distinct: select count(*) from (select user_id, country from {e} where amount < 500 union select user_id, country from {e} where amount >= 500)
decimal sum: select event, sum(price), avg(price) from {e} group by 1
decimal product: select sum(price * qty), sum(price * (1 - disc)) from {e}
hugeint sum: select user_id % 1000 k, sum(big), max(big) from {e} group by 1
decimal order limit: select id, price from {e} order by price desc, id limit 100
sort all by double: select sum(r * id % 7) from (select id, row_number() over (order by score, id) r from {e})
sort by text limit: select id, url from {e} order by url, id limit 100
group by large text: select count(*), max(n) from (select url, count(*) n from {e} group by 1)
cast text to number: select sum(num::bigint), sum(num::double) from {e}
cast number to text: select max(amount::varchar), max(price::varchar), sum(length(score::varchar)) from {e}
cast text to timestamp: select max(tst::timestamp), count(distinct tst::date) from {e}
try_cast: select sum(try_cast(messy as int)), count(*) from {e}
coalesce and case: select sum(case when amount < 100 then 1 when amount < 500 then 2 when amount < 900 then 3 else 4 end), sum(coalesce(nullif(country, 3), 0)) from {e}
greatest and round: select sum(greatest(score, amount / 1000.0, 0.5)), sum(round(score * 100, 1)) from {e}
in a long list: select count(*) from {e} where user_id in (select user_id * 3 from {u} where user_id < 30000)
hash of columns: select max(hash(user_id, event, ts)) > 0 from {e}
generate days and join: select d, count(e.id) from generate_series(timestamp '2026-01-01', timestamp '2026-06-30', interval 1 day) g(d) left join {e} e on e.ts >= g.d and e.ts < g.d + interval 1 day group by 1
