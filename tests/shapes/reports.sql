-- Queries of reports and notebooks over the tables of shop.sql: time series, regressions, text, histograms, correlated subqueries, set-like joins. `name: query`.
hourly series without gaps: with h as (select date_trunc('hour', ts) h, count(*) n from {s} group by 1), g as (select unnest(range(timestamp '2026-01-01', timestamp '2026-07-01', interval 1 hour)) h) select count(*), sum(coalesce(n, 0)) from g left join h using (h)
carried forward by hour: with h as (select date_trunc('hour', ts) h, product_id % 50 p, max(price) v from {s} where event = 'purchase' group by 1, 2) select p, sum(v) from (select p, last_value(v ignore nulls) over (partition by p order by h) v from h) group by 1
day over day change: select d, n - lag(n) over (order by d), n - lag(n, 7) over (order by d) from (select ts::date d, count(*) n from {s} group by 1)
year to date: select d, sum(r) over (partition by date_trunc('month', d) order by d) from (select ts::date d, sum(price) r from {s} group by 1)
trend by product: select count(*), max(b) from (select product_id, regr_slope(price::double, epoch(ts)) b from {s} group by 1)
regression by category: select category, regr_slope(price::double, quantity::double), regr_intercept(price::double, quantity::double), regr_r2(price::double, quantity::double) from {s} group by 1
z scores: select count(*) from (select price, avg(price) over (partition by category) m, stddev(price) over (partition by category) d from {s}) where abs(price - m) > 1.7 * d
outliers by quartiles: with q as (select category, quantile_cont(price, 0.25) a, quantile_cont(price, 0.75) b from {s} group by 1) select count(*) from {s} s join q using (category) where price > b + 0.4 * (b - a)
prices above the category average: select count(*) from {s} s where price > (select avg(price) from {s} x where x.category = s.category)
sessions above their customer's average: with n as (select customer_id, session_id, sum(price) r from {s} group by 1, 2) select count(*) from n where r > (select avg(r) from n m where m.customer_id = n.customer_id)
histogram of prices: select floor(price / 10) b, count(*), min(price), max(price) from {s} group by 1
histogram of session lengths: select least(d / 10, 60) b, count(*) from (select date_diff('second', min(ts), max(ts)) d from {s} group by session_id) group by 1
deciles of customers: select t, count(*), sum(r) from (select r, ntile(10) over (order by r desc, customer_id) t from (select customer_id, sum(price) r from {s} group by 1)) group by 1
recency frequency money: select r, f, m, count(*) from (select ntile(5) over (order by l, customer_id) r, ntile(5) over (order by n, customer_id) f, ntile(5) over (order by p, customer_id) m from (select customer_id, max(ts) l, count(*) n, sum(price) p from {s} where event = 'purchase' group by 1)) group by all
share of the top tenth: select sum(r) filter (where k <= 0.1) / sum(r) from (select r, percent_rank() over (order by r desc) k from (select customer_id, sum(price) r from {s} group by 1))
cumulative share: select count(*) from (select sum(r) over (order by r desc, product_id) / sum(r) over () c from (select product_id, sum(price) r from {s} group by 1)) where c <= 0.8
gini: select sum((2 * k - n - 1) * r::double) / (max(n) * sum(r::double)) from (select r, row_number() over (order by r, customer_id) k, count(*) over () n from (select customer_id, sum(price) r from {s} group by 1))
words of pages: select w, count(*) from (select unnest(string_split(page, '/')) w from {s}) group by 1 order by 2 desc, 1 limit 20
page numbers by regular expression: select regexp_extract(page, '/shop/([0-9]+)', 1)::int % 10 k, count(*), avg(price) from {s} group by 1
pages cleaned: select regexp_replace(page, '[0-9]+', 'N') p, count(*) from {s} group by 1
upper case labels: select upper(category) || ' / ' || device k, count(*) from {s} group by 1
label with formatted numbers: select category || ': ' || (quantity * 10)::varchar || '%' k, count(*) from {s} group by 1
concatenated keys: select count(*) from (select customer_id || '-' || product_id k, count(*) n from {s} group by 1) where n > 1
hashed customers: select substr(md5(customer_id::varchar), 1, 2) k, count(distinct customer_id) from {s} group by 1
bucket by hash: select hash(customer_id) % 2 = 0 b, count(*) > 0 from {s} group by 1
like any of three: select count(*) from {s} where page like '%/12%' or page like '%/7' or category like '%_1'
case labels: select case when price < 50 then 'low' when price < 150 then 'mid' when price < 250 then 'high' else 'top' end k, count(*), sum(quantity) from {s} group by 1
weekday and hour: select dayname(ts) d, hour(ts) h, count(*) from {s} group by 1, 2
month names: select strftime(ts, '%b %Y') m, count(*), sum(price) from {s} group by 1
quarter hours: select time_bucket(interval 15 minute, ts) t, device, count(*) from {s} group by 1, 2
business hours: select count(*) from {s} where hour(ts) between 9 and 17 and dayofweek(ts) between 1 and 5
age of customers at events: select date_diff('day', signed_up, ts) // 30 k, count(*) from {s} s join {c} c using (customer_id) group by 1
last touch before a purchase: select t.channel, count(*) from (select customer_id, ts from {s} where event = 'purchase') p asof join (select customer_id, ts, channel from {s} where event = 'page_view') t on p.customer_id = t.customer_id and p.ts >= t.ts group by 1
first touch: select f.channel, sum(p.price) from {s} p join (select customer_id, arg_min(channel, ts) channel from {s} group by 1) f using (customer_id) where p.event = 'purchase' group by 1
price at the time: select s.category, sum(s.quantity * f.price) from {s} s asof join {f} f on s.product_id = f.product_id and s.ts >= f.ts where s.event = 'purchase' group by 1
price before and after: select count(*), avg(n - p) from (select price p, lead(price) over (partition by product_id order by ts) n from {f}) where n is not null
intervals from changes: select count(*) from {s} s join (select product_id, ts a, lead(ts, 1, timestamp '2030-01-01') over (partition by product_id order by ts) b, price from {f}) f on s.product_id = f.product_id and s.ts >= f.a and s.ts < f.b
open offers by day: select d, count(*) from (select unnest(range(date '2026-01-01', date '2026-07-01', interval 1 day)) d) d join {o} o on d.d between o.starts and o.ends group by 1
customers of both: select count(*) from (select distinct customer_id from {s} where device = 'web') a join (select distinct customer_id from {s} where device = 'ios') b using (customer_id)
customers of only one device: select count(*) from (select customer_id from {s} group by 1 having count(distinct device) = 1)
never bought: select country, count(*) from {c} c where not exists (from {s} s where s.customer_id = c.customer_id and s.event = 'purchase' and s.price > 100) group by 1
bought in every category: select count(*) from (select customer_id from {s} group by 1 having count(distinct category) = (select count(distinct category) from {s}))
products never with a purchase in a month: select count(*) from (select distinct product_id from {s}) p where not exists (from {s} s where s.product_id = p.product_id and s.event = 'purchase' and s.ts >= timestamp '2026-06-01')
latest country by event: select country, event, count(*), max(ts) from {s} s left join {c} c using (customer_id) group by 1, 2
three joins: select c.country, o.category, count(*), sum(s.price * o.discount) from {s} s join {c} c using (customer_id) join (select product_id, category, max(discount) discount from {o} group by 1, 2) o using (product_id) group by 1, 2
join on two keys: select count(*), sum(a.price) from {s} a join (select customer_id, product_id, max(ts) t from {s} group by 1, 2) b on a.customer_id = b.customer_id and a.product_id = b.product_id and a.ts = b.t
join on text: select count(*), sum(n) from {s} s join (select page, count(*) n from {s} where event = 'purchase' group by 1) p using (page)
join on an expression: select count(*) from {s} s join {c} c on s.customer_id = c.customer_id + 1 where country = 'country_3'
join on a date: select count(*), sum(n) from {s} s join (select ts::date d, count(*) n from {s} group by 1) d on s.ts::date = d.d
or in a join: select count(*) from {s} s join {c} c on s.customer_id = c.customer_id and (c.country = 'country_1' or s.device = 'ios')
many constants: select count(*), sum(price) from {s} where product_id in (1, 5, 9, 13, 17, 21, 25, 29, 33, 37, 41, 45, 49, 53, 57, 61, 65, 69, 73, 77, 81, 85, 89, 93, 97, 101, 105, 109, 113, 117)
many texts: select count(*), sum(price) from {s} where page in ('/shop/1', '/shop/5', '/shop/9', '/shop/13', '/shop/17', '/shop/21', '/shop/25', '/shop/29', '/shop/33', '/shop/37', '/shop/41', '/shop/45')
in a list of rows: select count(*) from {s} where (category, device) in (('category_1', 'web'), ('category_2', 'ios'), ('category_3', 'android'))
rolling up twice: select sum(m), max(m) from (select category, max(r) m from (select category, product_id, sum(price) r from {s} group by 1, 2) group by 1)
averages of averages: select category, avg(a) from (select category, customer_id, avg(price) a from {s} group by 1, 2) group by 1
sums by three texts: select category, device, channel, event, count(*), sum(price), avg(quantity) from {s} group by 1, 2, 3, 4
ten aggregates: select category, count(*), sum(price), avg(price), min(price), max(price), sum(quantity), avg(quantity), min(ts), max(ts), stddev(price) from {s} group by 1
ten aggregates by customer: select count(*), sum(a), sum(b), max(c) from (select customer_id, count(*) n, sum(price) a, avg(price) b, min(price), max(price), sum(quantity), avg(quantity), min(ts), max(ts) c, stddev(price) from {s} group by 1)
product of factors: select category, exp(sum(ln(1 + quantity / 1000.0))) from {s} group by 1
geometric mean: select category, geomean(price + 1) from {s} group by 1
bits by customer: select count(*), sum(bit_count(b)) from (select customer_id, bit_or(1::bigint << (product_id % 60)::int) b from {s} group by 1)
booleans: select category, bool_or(price > 299), bool_and(quantity > 0), count_if(price > 100) from {s} group by 1
weighted average: select category, sum(price * quantity) / sum(quantity) from {s} group by 1
decimal ratio: select category, round(100.0 * sum(price) filter (where event = 'purchase') / sum(price), 2) from {s} group by 1
running balance: select max(b) from (select sum(case when event = 'purchase' then -price else price end) over (partition by customer_id order by ts, id) b from {s})
moving sum of an hour: select max(n) from (select count(*) over (partition by customer_id order by ts range between interval 1 hour preceding and current row) n from {s})
moving average of ten rows: select sum(a) from (select avg(price) over (partition by product_id order by ts, id rows 9 preceding) a from {s})
moving maximum: select sum(a) from (select max(price) over (partition by product_id order by ts, id rows between 20 preceding and 1 preceding) a from {s})
first value by session: select count(*) from (select page, first_value(page) over (partition by session_id order by ts, id) f from {s}) where page = f
nth value: select sum(v) from (select nth_value(price, 2) over (partition by session_id order by ts, id) v from {s})
cume_dist by category: select category, min(price) from (select category, price, cume_dist() over (partition by category order by price) c from {s}) where c > 0.99 group by 1
ranks of days: select category, d, r from (select category, ts::date d, rank() over (partition by category order by count(*) desc) r from {s} group by 1, 2) where r <= 3
two windows: select sum(a - b) from (select row_number() over (partition by customer_id order by ts, id) a, row_number() over (partition by customer_id order by price, id) b from {s})
lists of pages: select max(len(l)), sum(len(list_distinct(l))) from (select session_id, list(page order by ts, id) l from {s} group by 1)
items of a customer: select max(n), avg(n) from (select customer_id, count(distinct i) n from (select customer_id, unnest(items) i from {s}) group by 1)
items as a sum: select category, sum(list_sum(items)), max(len(items)) from {s} group by 1
items filtered: select count(*) from {s} where len(list_filter(items, lambda x: x < 100)) > 0
items joined to offers: select o.category, count(*) from (select unnest(items) i from {s} where event = 'purchase') s join (select distinct product_id, category from {o}) o on o.product_id = s.i group by 1
lines as amounts: select sum(l.n * l.sku) from (select unnest(lines) l from {s})
maps of counts: select category, map_from_entries(list((event, n) order by event)) from (select category, event, count(*) n from {s} group by 1, 2) group by 1
json numbers: select category, sum((props->>'$.discount')::double), max((props->'$.cart'->>'size')::int) from {s} group by 1
json rows filtered: select count(*) from {s} where props->>'$.campaign' = 'campaign_7' and (props->>'$.discount')::double > 10
json made: select count(*), max(length(j)) from (select json_object('id', id, 'event', event, 'price', price)::varchar j from {s})
structs made: select max(x.p), count(*) from (select {'p': price, 'q': quantity, 'c': category} x from {s})
top day of each product: select count(*), sum(n) from (select product_id, d, n from (select product_id, ts::date d, count(*) n from {s} group by 1, 2) qualify row_number() over (partition by product_id order by n desc, d) = 1)
top two of each page: select page, id, price from {s} qualify row_number() over (partition by page order by price desc, id) <= 2 order by 1, 3 desc, 2 limit 20
latest rows: select * exclude (items, lines, props) from {s} order by ts desc, id desc limit 100
page of a listing: select id, ts, page, price from {s} where category = 'category_3' order by price desc, id limit 50 offset 10000
most recent of a customer list: select * exclude (items, lines, props) from {s} where customer_id in (select customer_id from {c} where country = 'country_5' order by signed_up desc, 1 limit 100) order by ts desc, id limit 100
random split: select id % 10 < 8 train, count(*), avg(price), stddev(price) from {s} group by 1
sampled by hash: select count(*), avg(price) from {s} where customer_id % 100 = 7
wide sums: select sum(price), sum(price + 1), sum(price * 2), sum(quantity), sum(quantity * price), sum(product_id), avg(product_id), sum(customer_id), avg(customer_id), sum(session_id) from {s}
conversion with a z test: with r as (select props->>'$.variant' v, count(distinct customer_id) n, count(distinct customer_id) filter (where event = 'purchase') k from {s} group by 1) select (max(k * 1.0 / n) - min(k * 1.0 / n)) / sqrt(sum(k * 1.0 / n * (1 - k * 1.0 / n) / n)) from r
union of three sources: select k, count(*), sum(v) from (select 'web' k, price v from {s} where device = 'web' union all select 'ios', price from {s} where device = 'ios' union all select 'offers', discount from {o}) group by 1
difference of days: select a.d, a.n - b.n from (select ts::date d, count(*) n from {s} where device = 'web' group by 1) a full join (select ts::date d, count(*) n from {s} where device = 'ios' group by 1) b on a.d = b.d
existence by month: select date_trunc('month', signed_up) m, count(*), count(*) filter (where exists (from {s} s where s.customer_id = c.customer_id and s.event = 'purchase')) from {c} c group by 1
scalar subqueries in a row: select country, (select count(*) from {s} s where s.customer_id = c.customer_id) n, (select max(price) from {s} s where s.customer_id = c.customer_id) p from {c} c order by 2 desc, 3 desc, 1 limit 20
sums by quantity as columns: select sum(case when channel = 'web' and quantity = 0 then price else 0 end), sum(case when channel = 'web' and quantity = 1 then price else 0 end), sum(case when channel = 'web' and quantity = 2 then price else 0 end), sum(case when channel = 'web' and quantity = 3 then price else 0 end), sum(case when channel = 'web' and quantity = 4 then price else 0 end), sum(case when channel = 'web' and quantity = 5 then price else 0 end), sum(case when channel = 'web' and quantity = 6 then price else 0 end), sum(case when channel = 'web' and quantity = 7 then price else 0 end), sum(case when channel = 'web' and quantity = 8 then price else 0 end), sum(case when channel = 'web' and quantity = 9 then price else 0 end), sum(case when channel = 'web' and quantity = 10 then price else 0 end), sum(case when channel = 'web' and quantity = 11 then price else 0 end), sum(case when channel = 'web' and quantity = 12 then price else 0 end), sum(case when channel = 'web' and quantity = 13 then price else 0 end), sum(case when channel = 'web' and quantity = 14 then price else 0 end), sum(case when channel = 'web' and quantity = 15 then price else 0 end), sum(case when channel = 'web' and quantity = 16 then price else 0 end), sum(case when channel = 'web' and quantity = 17 then price else 0 end), sum(case when channel = 'web' and quantity = 18 then price else 0 end), sum(case when channel = 'web' and quantity = 19 then price else 0 end) from {s}
orders by quantity as columns: select category, sum(case when quantity = 0 then 1 else 0 end), sum(case when quantity = 1 then 1 else 0 end), sum(case when quantity = 2 then 1 else 0 end), sum(case when quantity = 3 then 1 else 0 end), sum(case when quantity = 4 then 1 else 0 end), sum(case when quantity = 5 then 1 else 0 end), sum(case when quantity = 6 then 1 else 0 end), sum(case when quantity = 7 then 1 else 0 end), sum(case when quantity = 8 then 1 else 0 end), sum(case when quantity = 9 then 1 else 0 end), sum(case when quantity = 10 then 1 else 0 end), sum(case when quantity = 11 then 1 else 0 end) from {s} group by 1
months as columns: select sum(case when ts >= date '2026-01-01' and ts < date '2026-02-01' then price else 0 end), sum(case when ts >= date '2026-02-01' and ts < date '2026-03-01' then price else 0 end), sum(case when ts >= date '2026-03-01' and ts < date '2026-04-01' then price else 0 end), sum(case when ts >= date '2026-04-01' and ts < date '2026-05-01' then price else 0 end), sum(case when ts >= date '2026-05-01' and ts < date '2026-06-01' then price else 0 end), sum(case when ts >= date '2026-06-01' and ts < date '2026-07-01' then price else 0 end) from {s}
months as columns by category: select category, sum(case when ts >= date '2026-01-01' and ts < date '2026-02-01' then price else 0 end), sum(case when ts >= date '2026-02-01' and ts < date '2026-03-01' then price else 0 end), sum(case when ts >= date '2026-03-01' and ts < date '2026-04-01' then price else 0 end), sum(case when ts >= date '2026-04-01' and ts < date '2026-05-01' then price else 0 end), sum(case when ts >= date '2026-05-01' and ts < date '2026-06-01' then price else 0 end), sum(case when ts >= date '2026-06-01' and ts < date '2026-07-01' then price else 0 end) from {s} group by 1
