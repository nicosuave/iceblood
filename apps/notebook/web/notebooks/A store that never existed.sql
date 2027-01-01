/* md
# A store that never existed

At first glance `google.tpc_ds_1g.store_sales` looks like five years of receipts from a six-store retail chain: **2,880,404 line items**, **240,000 tickets**, and **$5.27 billion** in gross sales from January 1998 to January 2003. In reality, not a single item ever crossed a counter. It is the synthetic 1 GB dataset of the TPC-DS database benchmark.

Can SQL prove the data was invented without knowing its name? Five forensic checks catch the generator red-handed, and then we run real retail analytics on the fake chain anyway.

Run a cell with *Ctrl* or *Cmd* and *Enter*, or press **App** at the top to see the charts without the SQL.
*/
;

-- @headline [Five years of an impossible retailer, 1998 to 2003]
-- metric { y: ["line items", "tickets", "gross sales $B", "net profit $B"] }
SELECT count(*) AS "line items",
       max(ss_ticket_number) AS tickets,
       round(sum(ss_ext_sales_price) / 1e9, 2) AS "gross sales $B",
       round(sum(ss_net_profit) / 1e9, 2) AS "net profit $B"
FROM google.tpc_ds_1g.store_sales;

/* md
## 1. Clue one: seasons built from flat blocks

Plot monthly gross sales across five years and the first giveaway jumps off the screen. From February to July, sales sit flat between **$45 million and $52 million a month**. In August they double to a second flat shelf (**$108 million to $118 million** through October), then step up again to **$161 million to $176 million** in November and December before falling right back in January. Every year repeats the same staircase, with no growth at all.
*/
;

-- @monthly_blocks [Gross store sales by month, 1998 to 2002, in $ millions]
-- area { x: "month", y: "sales $M" }
SELECT make_date(d.d_year::int, d.d_moy::int, 1) AS month,
       round(sum(s.ss_ext_sales_price) / 1e6, 1) AS "sales $M"
FROM google.tpc_ds_1g.store_sales s
JOIN google.tpc_ds_1g.date_dim d ON s.ss_sold_date_sk = d.d_date_sk
WHERE d.d_year BETWEEN 1998 AND 2002
GROUP BY ALL
ORDER BY month;

/* md
## 2. Clue two: everything goes missing at 4.5%

Real point-of-sale data has messy nulls: a missing customer ID when someone pays cash, never a missing date or store ID on a printed receipt. Here, `UNPIVOT` shows that **all six of these columns are null at the same 4.5% rate**, from `Date` (4.52%) to `Customer` (4.50%) to `Store` (4.51%) to `Net profit` (4.52%). It looks like the generator flips the same coin for each of them.
*/
;

-- @null_fingerprint [Share of null values across six columns, %]
-- bar { x: "column", y: "null %", sort: "none", references: [{ axis: "y", value: 4.5, label: "4.5%" }] }
UNPIVOT (
  SELECT round(100.0 * count(*) FILTER (ss_sold_date_sk IS NULL) / count(*), 2) AS "Date",
         round(100.0 * count(*) FILTER (ss_customer_sk IS NULL) / count(*), 2) AS "Customer",
         round(100.0 * count(*) FILTER (ss_store_sk IS NULL) / count(*), 2) AS "Store",
         round(100.0 * count(*) FILTER (ss_quantity IS NULL) / count(*), 2) AS "Quantity",
         round(100.0 * count(*) FILTER (ss_sales_price IS NULL) / count(*), 2) AS "Sales price",
         round(100.0 * count(*) FILTER (ss_net_profit IS NULL) / count(*), 2) AS "Net profit"
  FROM google.tpc_ds_1g.store_sales
) ON COLUMNS(*) INTO NAME "column" VALUE "null %";

/* md
## 3. Clue three: weekdays do not matter (against a real shop)

Real stores live by the calendar. Compare order lines in TPC-DS (year 2000) against a real wholesale retailer in the same catalog, **Iowa Liquor Sales** (`google.iowa_liquor_sales.sales`, March 2024). Iowa's deliveries run Monday to Friday (15.3% to 22.1% a day), drop to 5.1% on Sunday, and hit **0.0% on Saturday**. The invented retailer posts a dead-flat **13.9% to 14.9% every single day of the week**.
*/
;

-- @weekday_compare [Share of orders by weekday (%): TPC-DS (2000) vs Iowa Liquor (March 2024)]
-- bar { x: "weekday", y: ["TPC-DS (invented)", "Iowa liquor (real)"], sort: "none", stacked: false }
WITH fake AS (
  SELECT isodow(d.d_date) AS dow, dayname(d.d_date) AS weekday,
         round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS "TPC-DS (invented)"
  FROM google.tpc_ds_1g.store_sales s
  JOIN google.tpc_ds_1g.date_dim d ON s.ss_sold_date_sk = d.d_date_sk
  WHERE s.ss_sold_date_sk BETWEEN 2451545 AND 2451910
  GROUP BY ALL
), real_shop AS (
  SELECT isodow(date) AS dow, dayname(date) AS weekday,
         round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS "Iowa liquor (real)"
  FROM google.iowa_liquor_sales.sales
  WHERE date >= DATE '2024-03-01' AND date < DATE '2024-04-01'
  GROUP BY ALL
)
SELECT f.dow || ' ' || f.weekday AS weekday,
       f."TPC-DS (invented)",
       coalesce(r."Iowa liquor (real)", 0.0) AS "Iowa liquor (real)"
FROM fake f
LEFT JOIN real_shop r USING (dow)
ORDER BY f.dow;

/* md
## 4. Clue four: flat digits, straight quantities, and no Pareto

Natural prices roughly follow **Benford's Law**: about 30.1% start with `1`, tapering down to 4.6% for `9`. In TPC-DS, `ss_wholesale_cost` is drawn uniformly from $1 to $100, so **every leading digit 1 through 9 lands at 11.1%** (one ninth). Multiply two random numbers together (`ss_ext_sales_price`), and the product accidentally bends back toward Benford's curve (28.3% down to 4.3%), a good reminder to test raw columns too.
*/
;

-- @benford [First-digit share (%): wholesale cost vs extended sales vs Benford's Law]
-- line { x: "digit", y: ["wholesale cost", "extended sales", "Benford theory"] }
WITH wh AS (
  SELECT floor(ss_wholesale_cost / pow(10, floor(log10(ss_wholesale_cost))))::int AS digit,
         round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS "wholesale cost"
  FROM google.tpc_ds_1g.store_sales
  WHERE ss_wholesale_cost >= 1
  GROUP BY ALL
), ext AS (
  SELECT floor(ss_ext_sales_price / pow(10, floor(log10(ss_ext_sales_price))))::int AS digit,
         round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS "extended sales"
  FROM google.tpc_ds_1g.store_sales
  WHERE ss_ext_sales_price >= 1
  GROUP BY ALL
)
SELECT digit, "wholesale cost", "extended sales",
       round(100.0 * log10(1.0 + 1.0 / digit), 2) AS "Benford theory"
FROM wh
JOIN ext USING (digit)
ORDER BY digit;

/* md
Quantities are just as flat. An empirical CDF of `ss_quantity` draws a **ruler-straight diagonal from 1 to 100**: shoppers buy 99 units of an item just as often as they buy 1. And real catalogs obey Pareto's 80/20 rule, where a handful of hits carry most revenue. In 2000 across 9,783 active items, **the top 10% of items earn only 14.7% of revenue** (top 20% earn 27.7%), a gentle ramp with no blockbusters.
*/
;

-- @quantity_ecdf [Cumulative share of line items by quantity, 3,000 sampled rows]
-- ecdf { x: "quantity" }
SELECT ss_quantity AS quantity
FROM google.tpc_ds_1g.store_sales
WHERE ss_quantity IS NOT NULL
USING SAMPLE reservoir(3000 ROWS) REPEATABLE (7);

-- @item_pareto [Share of 2000 gross sales (%) by item revenue decile, 1 = top 10%]
-- bar { x: "decile", y: "share of sales %", sort: "none", labels: "share of sales %" }
WITH items AS (
  SELECT ss_item_sk, sum(ss_ext_sales_price) AS rev
  FROM google.tpc_ds_1g.store_sales
  WHERE ss_sold_date_sk BETWEEN 2451545 AND 2451910 AND ss_ext_sales_price IS NOT NULL
  GROUP BY ss_item_sk
), ranked AS (
  SELECT rev, ntile(10) OVER (ORDER BY rev DESC) AS d
  FROM items
)
SELECT 'D' || d::varchar AS decile, count(*) AS items,
       round(100.0 * sum(rev) / sum(sum(rev)) OVER (), 1) AS "share of sales %"
FROM ranked
GROUP BY d
ORDER BY d;

/* md
## 5. Clue five: every cart holds 8 to 16 items, and most lines lose money

Group by `ss_ticket_number` and another synthetic boundary appears: **every single one of the 240,000 baskets has between 8 and 16 items**, about 26,667 tickets of each size, never 1 and never 17, with an average ticket of **$13,170 to $26,263**.

Worse, the store loses money on 74% of its lines. In 2000, the average extended list price is **$3,830**, price cuts shave off **$1,909** (literally half), coupons take another **$192**, and wholesale cost is **$2,554**, leaving an average loss of **-$825 per line item** and **-$2.28 billion** across the five years.
*/
;

-- @baskets [Tickets by number of line items per basket, all 240,000 tickets]
-- bar { x: "items in basket", y: "tickets", sort: "none" }
SELECT items AS "items in basket", count(*) AS tickets,
       round(avg(paid), 0) AS "avg ticket $"
FROM (
  SELECT ss_ticket_number, count(*) AS items, sum(ss_net_paid) AS paid
  FROM google.tpc_ds_1g.store_sales
  GROUP BY ss_ticket_number
)
GROUP BY items
ORDER BY items;

-- @unit_economics [Average line-item economics in 2000, dollars per line]
-- waterfall { x: "component", y: "dollars", yFormat: "$,.0f" }
UNPIVOT (
  SELECT round(avg(ss_ext_list_price), 2) AS "List price",
         round(-avg(ss_ext_list_price - ss_ext_sales_price), 2) AS "Price cut",
         round(-avg(ss_coupon_amt), 2) AS "Coupon",
         round(-avg(ss_ext_wholesale_cost), 2) AS "Wholesale cost"
  FROM google.tpc_ds_1g.store_sales
  WHERE ss_sold_date_sk BETWEEN 2451545 AND 2451910
) ON COLUMNS(*) INTO NAME component VALUE dollars;

-- @profit_hist [Distribution of net profit per line item, 4,000 sampled rows]
-- histogram { x: "net profit $", bins: 40, references: [{ axis: "x", value: 0, label: "Break even" }] }
SELECT round(ss_net_profit, 2) AS "net profit $"
FROM google.tpc_ds_1g.store_sales
WHERE ss_net_profit IS NOT NULL
USING SAMPLE reservoir(4000 ROWS) REPEATABLE (7);

/* md
## 6. Real analytics on the fake chain: ROLLUP and co-purchased pairs

Even an invented retailer makes a clean workbench for analytical SQL. First, **`ROLLUP`** computes per-store and grand totals in one pass. Notice two more fingerprints: **all six stores (`1, 2, 4, 7, 8, 10`) are near-clones**, each selling **$843M to $849M**, losing **-$363M to -$367M**, and posting a **-43.0% to -43.4% margin**.
*/
;

-- @store_rollup [Store sales, net profit, and margin with ROLLUP subtotals, 1998 to 2002]
SELECT coalesce(s.ss_store_sk::varchar, 'All stores') AS store,
       coalesce(d.d_year::varchar, 'Total') AS year,
       count(*) AS lines,
       round(sum(s.ss_ext_sales_price) / 1e6, 1) AS "sales $M",
       round(sum(s.ss_net_profit) / 1e6, 1) AS "profit $M",
       round(100.0 * sum(s.ss_net_profit) / sum(s.ss_ext_sales_price), 1) AS "margin %"
FROM google.tpc_ds_1g.store_sales s
JOIN google.tpc_ds_1g.date_dim d ON s.ss_sold_date_sk = d.d_date_sk
WHERE s.ss_sold_date_sk BETWEEN 2450815 AND 2452640 AND s.ss_store_sk IS NOT NULL
GROUP BY ROLLUP (s.ss_store_sk, d.d_year)
HAVING d.d_year IS NULL OR s.ss_store_sk = 1
ORDER BY s.ss_store_sk NULLS LAST, d.d_year NULLS LAST;

/* md
Now run market-basket analysis on year 2000: self-join tickets to find items bought together most often. With thousands of items, independent draws would rarely pair the same two items twice. Instead, **items 1040 and 3953 appear together in 82 of 88 tickets (93.2% overlap)**, and **1040 and 9104 overlap 98.7% of the time**. It looks like the generator shuffles the items into one fixed list, picks a starting slot for each ticket, and walks straight down from there, so neighbors in that list keep landing in the same basket.
*/
;

-- @item_pairs [Top 10 co-purchased item pairs in 2000, with individual ticket counts]
WITH s AS (
  SELECT ss_ticket_number, ss_item_sk
  FROM google.tpc_ds_1g.store_sales
  WHERE ss_sold_date_sk BETWEEN 2451545 AND 2451910
), freq AS (
  SELECT ss_item_sk, count(*) AS tickets FROM s GROUP BY ss_item_sk
), pairs AS (
  SELECT a.ss_item_sk AS item_a, b.ss_item_sk AS item_b, count(*) AS together
  FROM s a
  JOIN s b ON a.ss_ticket_number = b.ss_ticket_number AND a.ss_item_sk < b.ss_item_sk
  GROUP BY ALL
  ORDER BY together DESC
  LIMIT 10
)
SELECT p.item_a AS "item A", p.item_b AS "item B", p.together AS "tickets together",
       fa.tickets AS "item A tickets", fb.tickets AS "item B tickets",
       round(100.0 * p.together / least(fa.tickets, fb.tickets), 1) AS "overlap %"
FROM pairs p
JOIN freq fa ON p.item_a = fa.ss_item_sk
JOIN freq fb ON p.item_b = fb.ss_item_sk
ORDER BY p.together DESC;

/* md
## 7. Running totals and percentiles by year

Pick any year from 1998 to 2002 to track its cumulative year-to-date gross sales against the five-year average, and compare the distribution of line-item profit across all six stores. Notice how tightly the two lines hug each other ($1,037.9M vs $1,026.0M in 2000) and how identical every store's box plot looks.
*/
;

/* input
name: year
label: Year
type: dropdown
options: [1998, 1999, 2000, 2001, 2002]
default: 2000
*/
;

-- @running_ytd [Cumulative year-to-date sales ($M) for selected year vs 5-year average]
-- line { x: "month", y: ["selected year", "5-year average"], xLabel: "Month of year" }
WITH monthly AS (
  SELECT d.d_year AS yr, d.d_moy AS month,
         sum(s.ss_ext_sales_price) / 1e6 AS sales_m
  FROM google.tpc_ds_1g.store_sales s
  JOIN google.tpc_ds_1g.date_dim d ON s.ss_sold_date_sk = d.d_date_sk
  WHERE d.d_year BETWEEN 1998 AND 2002
  GROUP BY ALL
), pivoted AS (
  SELECT month,
         sum(sales_m) FILTER (yr = {{year}}) AS sel,
         avg(sales_m) AS avg5
  FROM monthly
  GROUP BY month
)
SELECT month,
       round(sum(sel) OVER (ORDER BY month), 1) AS "selected year",
       round(sum(avg5) OVER (ORDER BY month), 1) AS "5-year average"
FROM pivoted
ORDER BY month;

-- @store_profit_box [Distribution of line-item net profit ($) by store in selected year]
-- box { x: "store", y: "net profit $", showOutliers: false }
SELECT store, "net profit $"
FROM (
  SELECT 'Store ' || s.ss_store_sk::varchar AS store,
         round(s.ss_net_profit, 2) AS "net profit $"
  FROM google.tpc_ds_1g.store_sales s
  JOIN google.tpc_ds_1g.date_dim d ON s.ss_sold_date_sk = d.d_date_sk
  WHERE d.d_year = {{year}} AND s.ss_store_sk IS NOT NULL AND s.ss_net_profit IS NOT NULL
)
USING SAMPLE reservoir(3000 ROWS) REPEATABLE (7);

/* md
**Try next:** switch the year dropdown to compare 1998 through 2002, or swap `ss_wholesale_cost` for `ss_list_price` in `@benford` to see how list prices behave.

Data: TPC-DS 1 GB benchmark (`tpc_ds_1g.store_sales` and `date_dim`) and Iowa Department of Commerce (`iowa_liquor_sales.sales`, March 2024), published as public Iceberg tables by Google.
*/
;
