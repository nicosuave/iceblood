-- Queries over the events of a web shop, as analysts write them. `name: query`, with {s} shop events, {c} customers, {o} offers with a start and an end, {f} price changes.
funnel of three steps: with v as (select customer_id, min(ts) t from {s} where event = 'product_view' group by 1), a as (select customer_id, min(ts) t from {s} where event = 'add_to_cart' group by 1), p as (select customer_id, min(ts) t from {s} where event = 'purchase' group by 1) select count(*), count(a.t), count(p.t) from v left join a on a.customer_id = v.customer_id and a.t > v.t left join p on p.customer_id = a.customer_id and p.t > a.t
funnel by case: select count(*) filter (where v is not null), count(*) filter (where c > v), count(*) filter (where p > c and c > v) from (select customer_id, min(case when event = 'product_view' then ts end) v, min(case when event = 'add_to_cart' then ts end) c, min(case when event = 'purchase' then ts end) p from {s} group by 1)
funnel in a session: select channel, count(*), sum(c), sum(p) from (select session_id, min(channel) channel, max((event = 'add_to_cart')::int) c, max((event = 'purchase')::int) p from {s} group by 1) group by 1
funnel within seven days: select count(distinct v.customer_id), count(distinct p.customer_id) from (select customer_id, ts from {s} where event = 'signup') v left join (select customer_id, ts from {s} where event = 'purchase') p on p.customer_id = v.customer_id and p.ts between v.ts and v.ts + interval 7 day
funnel by next event: select event, n, count(*) from (select event, lead(event) over (partition by customer_id order by ts, id) n from {s}) group by 1, 2
funnel with the time between: select median(date_diff('minute', c, p)) from (select session_id, min(ts) filter (where event = 'add_to_cart') c, max(ts) filter (where event = 'purchase') p from {s} group by 1) where p > c
funnel by lists: select count(*) from (select customer_id, list(event order by ts, id) l from {s} where event in ('product_view', 'add_to_cart', 'purchase') group by 1) where list_position(l, 'purchase') > list_position(l, 'add_to_cart')
paths of three events: select a, b, c, count(*) n from (select event a, lead(event, 1) over w b, lead(event, 2) over w c from {s} window w as (partition by session_id order by ts, id)) where c is not null group by 1, 2, 3 order by n desc, 1, 2, 3 limit 20
path text by session: select p, count(*) n from (select session_id, string_agg(event, ' > ' order by ts, id) p from {s} where event <> 'page_view' group by 1) group by 1 order by 2 desc, 1 limit 20
retention by week: with f as (select customer_id, min(date_trunc('week', ts)) w from {s} group by 1) select f.w, date_diff('week', f.w, date_trunc('week', s.ts)) k, count(distinct s.customer_id) from {s} s join f using (customer_id) group by 1, 2
retention by day flags: with d as (select distinct customer_id, ts::date d from {s}), f as (select customer_id, min(d) f from d group by 1) select f, count(distinct customer_id), count(distinct case when d = f + 1 then customer_id end), count(distinct case when d = f + 7 then customer_id end), count(distinct case when d = f + 30 then customer_id end) from d join f using (customer_id) group by 1
retention by self join: with d as (select distinct customer_id, date_trunc('month', ts) m from {s}) select a.m, count(*), count(b.customer_id) from d a left join d b on a.customer_id = b.customer_id and b.m = a.m + interval 1 month group by 1
cohort revenue: select date_trunc('month', c.signed_up) m, date_diff('month', c.signed_up, s.ts) k, sum(s.price * s.quantity) from {s} s join {c} c using (customer_id) where s.event = 'purchase' group by 1, 2
churned customers: select count(*) from (select customer_id from {s} group by 1 having max(ts) < timestamp '2026-06-01')
returning after a pause: select count(distinct customer_id) from (select customer_id, ts - lag(ts) over (partition by customer_id order by ts) gap from {s}) where gap > interval 30 day
new and returning by day: with f as (select customer_id, min(ts::date) f from {s} group by 1) select s.ts::date d, count(distinct case when f = s.ts::date then customer_id end), count(distinct case when f < s.ts::date then customer_id end) from {s} s join f using (customer_id) group by 1
sessions from pauses: with g as (select customer_id, ts, id, case when ts - lag(ts) over (partition by customer_id order by ts, id) <= interval 30 minute then 0 else 1 end new from {s}), n as (select customer_id, ts, sum(new) over (partition by customer_id order by ts, id) k from g) select count(*), avg(n), avg(epoch(d)) from (select customer_id, k, count(*) n, max(ts) - min(ts) d from n group by 1, 2)
session length: select device, avg(epoch(d)), quantile_cont(epoch(d), 0.9) from (select session_id, min(device) device, max(ts) - min(ts) d from {s} group by 1) group by 1
bounced sessions: select channel, avg((n = 1)::int) from (select session_id, min(channel) channel, count(*) n from {s} group by 1) group by 1
landing and exit page: select a, z, count(*) n from (select session_id, arg_min(page, ts) a, arg_max(page, ts) z from {s} group by 1) group by 1, 2 order by n desc, 1, 2 limit 10
events before a purchase: select avg(n) from (select session_id, count(*) filter (where ts < p) n from (select session_id, ts, min(case when event = 'purchase' then ts end) over (partition by session_id) p from {s}) where p is not null group by 1)
session number of a customer: select k, count(*) from (select customer_id, session_id, row_number() over (partition by customer_id order by min(ts), session_id) k from {s} group by 1, 2) where k <= 10 group by 1
first purchase session: select count(*), sum(k) from (select customer_id, session_id, dense_rank() over (partition by customer_id order by session_id) k, event from {s} qualify event = 'purchase' and row_number() over (partition by customer_id, event order by ts, id) = 1)
deduplicate latest: select count(*), sum(price) from (select * from {s} qualify row_number() over (partition by customer_id, product_id order by ts desc, id desc) = 1)
deduplicate by session and event: select count(*), sum(quantity) from (select * from {s} qualify row_number() over (partition by session_id, event order by ts, id) = 1)
deduplicate whole rows: select count(*) from (select distinct customer_id, event, product_id, date_trunc('minute', ts) from {s})
deduplicate against the event before: select count(*) from (select id from {s} qualify event is distinct from lag(event) over (partition by session_id order by ts, id))
deduplicate by rank: select count(*), min(id) from (select id from {s} qualify rank() over (partition by customer_id, event order by price desc) = 1)
latest state joined back: select count(*), sum(s.price) from {s} s join (select customer_id, max(id) id from {s} group by 1) l on s.id = l.id
second purchase: select count(*), avg(price) from (select price from {s} where event = 'purchase' qualify row_number() over (partition by customer_id order by ts, id) = 2)
top products by category: select category, product_id, r from (select category, product_id, sum(price * quantity) r from {s} where event = 'purchase' group by 1, 2) qualify row_number() over (partition by category order by r desc, product_id) <= 3
islands of days: with d as (select distinct customer_id, ts::date d from {s}), g as (select customer_id, d, d - row_number() over (partition by customer_id order by d)::int k from d) select max(n), avg(n) from (select customer_id, k, count(*) n from g group by 1, 2)
islands of equal events: select event, max(n) from (select customer_id, event, k, count(*) n from (select customer_id, event, row_number() over (partition by customer_id order by ts, id) - row_number() over (partition by customer_id, event order by ts, id) k from {s}) group by 1, 2, 3) group by 1
islands by a running sum: select max(n) from (select customer_id, k, count(*) n from (select customer_id, count(*) filter (where event = 'purchase') over (partition by customer_id order by ts, id) k from {s}) group by 1, 2)
gaps in ids: select count(*), max(g) from (select id - lag(id) over (order by id) g from {s} where quantity > 1) where g > 1
days without a sale: select count(*) from (select unnest(range(date '2026-01-01', date '2026-07-01', interval 1 day)) d) d cross join (select distinct product_id from {s}) p left join (select distinct product_id, ts::date d from {s} where event = 'purchase') x on x.product_id = p.product_id and x.d = d.d where x.d is null
longest pause by customer: select max(g), avg(epoch(g)) from (select customer_id, max(ts - p) g from (select customer_id, ts, lag(ts) over (partition by customer_id order by ts) p from {s}) group by 1)
running distinct customers: with f as (select customer_id, min(ts::date) d from {s} group by 1) select d, sum(count(*)) over (order by d) from f group by 1
running distinct products by customer: select sum(n), max(n) from (select sum(new) over (partition by customer_id order by ts, id) n from (select customer_id, ts, id, (row_number() over (partition by customer_id, product_id order by ts, id) = 1)::int new from {s}))
distinct in a window: select max(n) from (select count(distinct category) over (partition by customer_id order by ts, id) n from {s})
active in seven days: with d as (select distinct ts::date d, customer_id from {s}) select x.d, count(distinct d.customer_id) from (select distinct ts::date d from {s}) x join d on d.d between x.d - 6 and x.d group by 1
stickiness: select avg(n) from (select customer_id, date_trunc('month', ts) m, count(distinct ts::date) n from {s} group by 1, 2)
running total by month: select sum(t) from (select sum(price * quantity) over (partition by customer_id, date_trunc('month', ts) order by ts, id) t from {s} where event = 'purchase')
growth by week: select w, n, n * 1.0 / lag(n) over (order by w) - 1 from (select date_trunc('week', ts) w, count(distinct customer_id) n from {s} group by 1)
moving average by day and category: select category, d, avg(r) over (partition by category order by d rows between 6 preceding and current row) from (select category, ts::date d, sum(price) r from {s} group by 1, 2)
pivot of events by day: select * from (pivot (select ts::date d, event from {s}) on event using count(*) group by d)
pivot of revenue by month: select * from (pivot (select category, month(ts) m, price from {s} where event = 'purchase') on m using sum(price) group by category)
pivot by customer: select sum(web), sum(ios), max(android) from (select customer_id, count(*) filter (where device = 'web') web, count(*) filter (where device = 'ios') ios, count(*) filter (where device = 'android') android from {s} group by 1)
unpivot: select n, sum(v) from (unpivot (select id, price::double a, quantity::double b, product_id::double c from {s}) on a, b, c into name n value v) group by 1
unpivot by customer: select n, customer_id, sum(v) from (unpivot (select customer_id, price::double a, quantity::double b, product_id::double c from {s}) on a, b, c into name n value v) group by all order by 3 desc, 1, 2 limit 10
unpivot of sparse columns: select n, id % 3000000 k, sum(v) from (unpivot (select id, case when id % 20 = 0 then quantity end a, case when id % 20 = 1 then quantity end b, case when id % 20 = 2 then quantity end c from {s}) on a, b, c into name n value v) group by all order by 3 desc, 1, 2 limit 10
products below thresholds: select d, channel, count(*), sum(price) from {s} t, unnest([5, 50, 500]) u(d) where product_id < d group by 1, 2
unpivot by lateral values: select n, sum(v) from {s} t, lateral (values ('a', price::double), ('b', quantity::double), ('c', product_id::double)) u(n, v) group by 1
unpivot by lateral union: select n, sum(v) from {s} t, lateral (select 'a' n, price::double v union all select 'b', quantity::double union all select 'c', product_id::double) u group by 1
unpivot by two unnests: select n, sum(v) from (select unnest(['a', 'b', 'c']) n, unnest([price::double, quantity::double, product_id::double]) v from {s}) group by 1
unpivot by a series: select i, sum(case when i = 0 then price when i = 1 then quantity else product_id end) from {s}, range(3) r(i) group by 1
price bands from values: select name, count(*), sum(price) from {s} t join (values ('low', 0, 100), ('mid', 100, 1000), ('high', 1000, 100000)) u(name, a, b) on product_id >= a and product_id < b group by 1
shares by cube: select category, device, channel, sum(price) from {s} group by cube (category, device, channel)
unnest items with customers: select c.country, i, count(*) n from (select customer_id, unnest(items) i from {s} where event = 'purchase') s join {c} c using (customer_id) group by 1, 2 order by n desc, 1, 2 limit 10
unnest items with offers: select o.category, count(*), sum(o.discount) from (select ts, unnest(items) i from {s} where event = 'purchase') s join {o} o on s.i = o.product_id and s.ts between o.starts and o.ends group by 1
items bought together: select a, b, count(*) n from (select id, unnest(items) a from {s} where event = 'purchase') x join (select id, unnest(items) b from {s} where event = 'purchase') y using (id) where a < b group by 1, 2 order by n desc, 1, 2 limit 10
products bought together by session: select a.product_id a, b.product_id b, count(*) n from {s} a join {s} b on a.session_id = b.session_id and a.product_id < b.product_id where a.event = 'purchase' and b.event = 'purchase' group by 1, 2 order by n desc, 1, 2 limit 10
unnest structs: select x.sku % 100 k, sum(x.n) from (select unnest(lines) x from {s} where event = 'purchase') group by 1
list aggregates: select category, avg(list_sum(items)), max(len(items)) from {s} group by 1
distinct items by customer: select max(n), avg(n) from (select customer_id, count(distinct i) n from (select customer_id, unnest(items) i from {s}) group by 1)
json field by day: select ts::date d, props->>'$.campaign' c, count(*) from {s} group by 1, 2
json field with distinct customers: select props->>'$.campaign' c, count(distinct customer_id) from {s} group by 1
json filter and sum: select props->>'$.campaign' c, sum((props->>'$.discount')::double) from {s} where props->>'$.variant' = 'b' group by 1
json nested by customer: select max(n), avg(n) from (select customer_id, sum((props->'$.cart'->>'size')::int) n from {s} group by 1)
json latest by customer: select v, count(*) from (select customer_id, arg_max(props->>'$.variant', ts) v from {s} group by 1) group by 1
json list elements: select t, count(*) from (select unnest((props->'$.tags')::varchar[]) t from {s}) group by 1
experiment by variant: select v, count(*), avg(p), stddev(p) from (select customer_id, max(props->>'$.variant') v, sum(case when event = 'purchase' then price end) p from {s} group by 1) group by 1
offers by range join: select o.id, count(*), sum(s.price) from {s} s join {o} o on s.product_id = o.product_id and s.ts >= o.starts and s.ts < o.ends group by 1
offers by range join without a key: select o.id, count(*) from (select * from {o} where id < 500) o join {s} s on s.ts between o.starts and o.ends where s.event = 'purchase' group by 1
price at the time by asof: select sum(s.quantity * f.price) from {s} s asof join {f} f on s.product_id = f.product_id and s.ts >= f.ts where s.event = 'purchase'
price at the time by lead: select sum(s.quantity * f.price) from {s} s join (select *, lead(ts, 1, timestamp '2100-01-01') over (partition by product_id order by ts) e from {f}) f on s.product_id = f.product_id and s.ts >= f.ts and s.ts < f.e where s.event = 'purchase'
events within an hour of signup: select b.event, count(*) from {s} a join {s} b on a.customer_id = b.customer_id and b.ts > a.ts and b.ts <= a.ts + interval 1 hour where a.event = 'signup' group by 1
buckets of price: select b, count(*) from (select case when price < 10 then 'low' when price < 50 then 'middle' when price < 200 then 'high' else 'top' end b from {s}) group by 1
buckets by a table: select b.k, count(*) from {s} s join (values (0, 0, 10), (1, 10, 50), (2, 50, 200), (3, 200, 1000)) b(k, lo, hi) on s.price >= b.lo and s.price < b.hi group by 1
attribution to the last channel: select ch, sum(price) from (select event, price, last_value(case when channel <> 'direct' then channel end ignore nulls) over (partition by customer_id order by ts, id) ch from {s}) where event = 'purchase' group by 1
attribution to the first channel: select f, sum(price) from (select event, price, first_value(channel) over (partition by customer_id order by ts, id) f from {s}) where event = 'purchase' group by 1
attribution shares: select channel, sum(r / n) from (select channel, r, count(*) over (partition by customer_id) n from (select customer_id, channel, sum(case when event = 'purchase' then price else 0 end) over (partition by customer_id) r from {s}) where r > 0) group by 1
recency frequency money: select r, f, count(*) from (select ntile(5) over (order by max(ts), customer_id) r, ntile(5) over (order by count(*), customer_id) f, sum(price) m from {s} where event = 'purchase' group by customer_id) group by 1, 2
top tenth of customers: select sum(m) filter (where k = 1) / sum(m) from (select ntile(10) over (order by sum(price) desc, customer_id) k, sum(price) m from {s} where event = 'purchase' group by customer_id)
customers with every category: select count(*) from (select customer_id from {s} group by 1 having count(distinct category) = 20)
customers without a purchase: select c.country, count(*) from {c} c where not exists (select 1 from {s} s where s.customer_id = c.customer_id and s.event = 'purchase') group by 1
cart left behind: select count(*) from {s} a where a.event = 'add_to_cart' and not exists (select 1 from {s} p where p.session_id = a.session_id and p.event = 'purchase' and p.ts > a.ts)
outliers by category: select count(*) from (select price, avg(price) over (partition by category) a, stddev(price) over (partition by category) d from {s}) where price > a + 2 * d
hour of day by weekday: select dayname(ts) d, hour(ts) h, count(*), count(distinct session_id) from {s} group by 1, 2
median of session revenue: select channel, median(r) from (select session_id, min(channel) channel, sum(price * quantity) r from {s} where event = 'purchase' group by 1) group by 1
running revenue by a self join: select a.d, sum(b.price) from (select distinct ts::date d from {s}) a join {s} b on b.ts::date <= a.d group by 1
revenue of the last 7 days by a self join: select a.d, count(*), sum(b.price) from (select distinct ts::date d from {s}) a join {s} b on b.ts::date between a.d - 6 and a.d group by 1
running count by a subquery: select d, (select count(*) from {s} where ts::date <= d) from (select distinct ts::date d from {s})
customers of the last 30 days: select a.d, count(distinct b.customer_id) from (select distinct ts::date d from {s}) a join {s} b on b.ts::date between a.d - 29 and a.d group by 1
back the next day by a self join: select a.ts::date d, count(distinct a.customer_id) from {s} a join {s} b on a.customer_id = b.customer_id and b.ts::date = a.ts::date + 1 group by 1
active and active a week later: select a.ts::date d, count(distinct a.customer_id), count(distinct b.customer_id) from {s} a left join {s} b on a.customer_id = b.customer_id and b.ts::date = a.ts::date + 7 group by 1
latest price by a lateral limit: select count(*), sum(p) from {c} c, lateral (select price p from {s} s where s.customer_id = c.customer_id order by ts desc limit 1)
two lowest and highest prices: select category, count(*), min(price, 2), max(price, 2) from {s} group by 1
last three visits by customer: select customer_id, max(ts, 3) from {s} group by 1
channels of each category: select category, list_sort(list(distinct channel)) from {s} group by 1
latest three products by customer: select customer_id, arg_max(product_id, ts, 3) from {s} group by 1
first and last visits by category: select category, arg_min(id, ts, 2), arg_max(id, ts, 3), count(*) from {s} group by 1
dearest three by a list: select category, (list(id order by price desc, id))[1:3] from {s} group by 1
latest ten by channel and device: select channel, device, sum(price) from (select channel, device, price from {s} qualify row_number() over (partition by channel, device order by ts desc, id) <= 10) group by 1, 2
median distance from the median price: select category, mad(price), median(price) from {s} group by 1
prices as text: select category, max(printf('%.2f', price)), max(format('{{}}-{{}}', event, product_id)) from {s} group by 1
pairs of customer and category: select count(distinct (customer_id, category)) from {s}
median price and channels of each category: select category, median(price), string_agg(distinct channel, ',' order by channel) from {s} group by 1
median and most frequent quantity: select category, mode(quantity), median(quantity), count(distinct customer_id) from {s} group by 1
orders above the median of their category: select category, count(*) from (select category, price, median(price) over (partition by category) m from {s}) where price > 2 * m group by 1
outliers by quartiles: select category, count(*) from (select category, price, quantile_cont(price, 0.25) over (partition by category) a, quantile_cont(price, 0.75) over (partition by category) z from {s}) where price > z + 1.5 * (z - a) group by 1
orders above the median of all: select category, count(*) filter (where price > m) from (select category, price, median(price) over () m from {s}) group by 1
orders above the median of their category by a subquery: select count(*) from {s} a where price > (select median(price) from {s} b where b.category = a.category)
average of the customers' median prices by country: select country, avg((select median(price) from {s} s where s.customer_id = c.customer_id)) from {c} c group by 1
customers with most kinds of products bought: select customer_id, count(*) from (select customer_id, product_id from {s} qualify row_number() over (partition by customer_id, product_id order by ts desc) = 1) group by 1 order by 2 desc, 1 limit 10
last events of sessions by category: select category, sum(price) from {s} a where not exists (select 1 from {s} b where b.session_id = a.session_id and b.ts > a.ts) group by 1
revenue of the first categories: select category, sum(price) from {s} group by all order by all limit 10
events of the first categories by device: select category, device, count(*) from {s} group by all order by all limit 10
customers never seen with a bad price: select category, sum(price) from {s} a where not exists (select 1 from {s} b where b.customer_id = a.customer_id and b.price < 0) group by 1
