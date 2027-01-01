/* md
# What Iowa drinks

Iowa runs a state liquor monopoly: every bottle of spirits a grocery store, liquor shop or bar supplier buys comes through the state warehouse. That leaves **34 million wholesale orders** from January 2012 to April 2026 in Google's public Iceberg table. These are **orders by stores, not purchases by people at a checkout counter**, which explains nearly every pattern below.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @totals [Fourteen years of state wholesale orders in four numbers]
-- metric { y: ["orders", "bottles, M", "wholesale, $B", "liters, M"] }
SELECT count(*) AS orders,
       round(sum(bottles_sold) / 1e6, 1) AS "bottles, M",
       round(sum(sale_dollars) / 1e9, 2) AS "wholesale, $B",
       round(sum(volume_sold_liters) / 1e6, 1) AS "liters, M"
FROM google.iowa_liquor_sales.sales;

-- @by_month [Wholesale liquor sales per month in millions of dollars, 2012 to April 2026]
-- area { x: "month", y: "sales, $M", yFormat: "$,.0f" }
SELECT date_trunc('month', date)::date AS month,
       round(sum(sale_dollars) / 1e6, 2) AS "sales, $M"
FROM google.iowa_liquor_sales.sales
GROUP BY ALL
ORDER BY month;

/* md
Monthly wholesale sales climbed steadily for eight years, then **jumped in 2020 and 2021** as drinking moved from bars into homes, rising from $349M in 2019 to $397M in 2020 and $428M in 2021. Sales peaked at $447M in 2024 before dipping to $425M in 2025. Two caveats sit in the data: 2026 stops on April 30, and negative credit invoices for store returns appear starting in July 2022.

## 1. The 50 percent rule

The state sets the wholesale price: it buys spirits from distillers (`state_bottle_cost`) and sells them to stores at a **fixed 50% markup** (`state_bottle_retail = 1.5 * state_bottle_cost`). Plot 2,500 sampled orders and almost every dot from late 2016 onward falls on one straight line. The dots floating slightly above it come from **before September 2016**, when temporary price cuts lowered the recorded cost while retail stayed at regular price.
*/
;

-- @markup [State bottle cost vs state retail price in dollars, 2,500 sampled orders]
-- scatter { x: "cost, $", y: "retail, $", color: "era" }
SELECT cost AS "cost, $", retail AS "retail, $", era
FROM (
  SELECT state_bottle_cost AS cost,
         state_bottle_retail AS retail,
         if(date < '2016-09-01', '2012 to Aug 2016', 'Sep 2016 to 2026') AS era
  FROM google.iowa_liquor_sales.sales
  WHERE state_bottle_cost BETWEEN 1 AND 50
    AND state_bottle_retail BETWEEN 1 AND 85
) USING SAMPLE reservoir(2500 ROWS) REPEATABLE (7);

/* md
## 2. Tequila and whiskey liqueurs pull away

In August 2016 Iowa reorganized its liquor categories: `VODKA 80 PROOF` became `AMERICAN VODKAS`, `TEQUILA` split into `100% AGAVE TEQUILA` and `MIXTO TEQUILA`, and `AMERICAN COCKTAILS` became `COCKTAILS/RTD`. A `CASE` of regular expressions stitches the 14 full years back together, indexed to 2012 = 100. **Whiskey liqueurs (led by Fireball) quadrupled and tequila more than tripled**, overtaking rum in total dollars, while ready-to-drink cocktails jumped in 2020 and held their gains.
*/
;

-- @spirits [Wholesale dollars by spirit family, 2012 = 100, 2012 to 2025]
-- line { x: "year", y: "index", color: "spirit", references: [{ axis: "y", value: 100, label: "2012" }] }
WITH yearly AS (
  SELECT date_trunc('year', date)::date AS year,
         CASE
           WHEN regexp_matches(category_name, '(?i)vodka') THEN 'Vodka'
           WHEN regexp_matches(category_name, '(?i)whiskey liqueur') THEN 'Whiskey liqueur'
           WHEN regexp_matches(category_name, '(?i)whisk|bourbon|scotch|rye') THEN 'Whiskey'
           WHEN regexp_matches(category_name, '(?i)tequila|mezcal') THEN 'Tequila'
           WHEN regexp_matches(category_name, '(?i)rum') THEN 'Rum'
           WHEN regexp_matches(category_name, '(?i)cocktail|rtd') THEN 'Cocktails/RTD'
         END AS spirit,
         sum(sale_dollars) AS sales
  FROM google.iowa_liquor_sales.sales
  WHERE date < '2026-01-01' AND category_name IS NOT NULL
  GROUP BY ALL
)
SELECT year,
       spirit,
       round(100.0 * sales / first(sales ORDER BY year) OVER (PARTITION BY spirit), 1)
         AS index
FROM yearly
WHERE spirit IS NOT NULL
ORDER BY year, spirit;

/* md
## 3. How Tito's took the vodka shelf

No single brand rewrote a shelf like Tito's. In 2012 it sat in sixth place among these top vodkas at **$0.50M**, far behind Smirnoff ($7.35M), Absolut ($7.09M) and Iowa's own Hawkeye ($6.80M). **Tito's passed Hawkeye in 2016, took first place from Smirnoff in 2017**, and reached **$31.16M in 2025**, more than all five rivals combined.
*/
;

-- @vodka_race [Annual wholesale sales of top vodka brands in $M, 2012 to 2025]
-- line { x: "year", y: "sales, $M", color: "brand", yFormat: "$,.0f" }
SELECT date_trunc('year', date)::date AS year,
       CASE
         WHEN item_description ILIKE 'TITO%' THEN 'Tito''s'
         WHEN item_description ILIKE 'SMIRNOFF%' THEN 'Smirnoff'
         WHEN item_description ILIKE 'ABSOLUT %' THEN 'Absolut'
         WHEN item_description ILIKE 'HAWKEYE%' THEN 'Hawkeye'
         WHEN item_description ILIKE 'GREY GOOSE%' THEN 'Grey Goose'
         WHEN item_description ILIKE 'UV %' THEN 'UV'
       END AS brand,
       round(sum(sale_dollars) / 1e6, 2) AS "sales, $M"
FROM google.iowa_liquor_sales.sales
WHERE date < '2026-01-01'
  AND (item_description ILIKE 'TITO%' OR item_description ILIKE 'SMIRNOFF%'
    OR item_description ILIKE 'ABSOLUT %' OR item_description ILIKE 'HAWKEYE%'
    OR item_description ILIKE 'GREY GOOSE%' OR item_description ILIKE 'UV %')
GROUP BY ALL
ORDER BY year, brand;

/* md
## 4. When bars closed, liter bottles vanished

Bottle size tells you where spirits get poured. Bars buy **1-liter** bottles for the speed rail; home drinkers buy 750 ml fifths and 1.75-liter handles. In **2020 the 1-liter share plunged from 21.2% to 15.3%** as bars closed, and it never came back. Over the same span, **tiny bottles (200 ml and under) grew more than sixfold**, from 1.6% of wholesale dollars in 2012 to 10.4% in 2025.
*/
;

-- @bottle_sizes [Share of wholesale dollars by bottle size in %, 2012 to 2025]
-- area { x: "year", y: "share, %", color: "size" }
WITH sizes AS (
  SELECT date_trunc('year', date)::date AS year,
         CASE
           WHEN bottle_volume_ml <= 200 THEN '1 Tiny (<= 200 ml)'
           WHEN bottle_volume_ml = 375 THEN '2 Pint (375 ml)'
           WHEN bottle_volume_ml = 750 THEN '3 Fifth (750 ml)'
           WHEN bottle_volume_ml = 1000 THEN '4 Liter (bar)'
           WHEN bottle_volume_ml = 1750 THEN '5 Handle (1.75 L)'
           ELSE '6 Other'
         END AS size,
         sum(sale_dollars) AS sales
  FROM google.iowa_liquor_sales.sales
  WHERE date < '2026-01-01'
  GROUP BY ALL
)
SELECT year,
       size,
       round(100.0 * sales / sum(sales) OVER (PARTITION BY year), 1) AS "share, %"
FROM sizes
ORDER BY year, size;

/* md
Tiny bottles also hide an accounting surprise. **Fireball sells more bottles than any other label in Iowa**, led by 14.87 million individual 100 ml pocket bottles at $1.44 wholesale (while Tito's earns the most money). Look at the 50 ml rows, though: a single "bottle" of a Fireball Mini Sleeve costs $6.54, a Mini Dispenser $40.46 and a Party Bucket $78.85, because the table counts whole sleeves and buckets as one unit.
*/
;

-- @tiny_bottles [Top 10 tiny-bottle items (50 ml and 100 ml) by wholesale dollars, all years]
SELECT upper(trim(item_description)) AS item,
       bottle_volume_ml AS ml,
       sum(bottles_sold) AS units,
       round(sum(sale_dollars) / 1e6, 2) AS "sales, $M",
       round(avg(state_bottle_retail), 2) AS "avg retail, $"
FROM google.iowa_liquor_sales.sales
WHERE bottle_volume_ml IN (50, 100)
GROUP BY ALL
ORDER BY "sales, $M" DESC
LIMIT 10;

/* md
## 5. Christmas starts in October

Because these are warehouse deliveries to stores, the calendar has **pale weekends** and white holes on federal holidays when the state warehouse is shut. The heaviest ordering arrives **the week before the holidays themselves**: late June before the Fourth of July, mid-November before Thanksgiving, mid-December before Christmas, and an early-October surge right in the middle of football season.
*/
;

-- @calendar_2024 [Daily wholesale sales in $M across 2024]
-- calendar-heatmap { x: "day", y: "sales, $M", weekStart: "monday" }
SELECT date AS day, round(sum(sale_dollars) / 1e6, 2) AS "sales, $M"
FROM google.iowa_liquor_sales.sales
WHERE date >= '2024-01-01' AND date < '2025-01-01'
GROUP BY ALL
ORDER BY day;

/* md
Group 2024 into 52 complete weeks on a control chart and that wholesale lead time jumps off the page. **Sales hit $10.07M in early October, $10.55M in early November, $10.27M the week before Thanksgiving and $10.28M the week before Christmas**, while Thanksgiving week ($8.14M) and Christmas week ($8.57M) dip as stores work down stock and the warehouse closes for the holiday. The quietest week of the year is mid-January ($6.33M).
*/
;

-- @weekly_pulse [Weekly wholesale sales in $M across 52 weeks of 2024, three-sigma limits]
-- control { x: "week", y: "sales, $M" }
SELECT date_trunc('week', date)::date AS week,
       round(sum(sale_dollars) / 1e6, 2) AS "sales, $M"
FROM google.iowa_liquor_sales.sales
WHERE date >= '2024-01-01' AND date < '2024-12-30'
GROUP BY ALL
ORDER BY week;

/* md
## 6. Bar suppliers, warehouse clubs, and the 100th county

Bottle sizes also unmask the biggest buyers in Iowa. Under state rules, bars and restaurants buy from licensed retail stores, which is why **Hy-Vee #3 BDI ($106.2M in 1 L bottles), Central City 2 ($92.7M), Benz Distributing and Mount Vernon's Wilkie Liquors spend between 57% and 70% of their dollars in 1-liter bar bottles**. Compare Costco in West Des Moines: $31.7M of its $50.5M went to 1.75-liter handles.
*/
;

-- @top_stores [Top 10 stores all time by wholesale $M, split by bottle size]
-- bar { x: "store", y: ["1 L (bar)", "1.75 L (handle)", "Other sizes"], sort: "none" }
WITH cleaned AS (
  SELECT CASE
           WHEN store_name ILIKE 'HY-VEE #3 / BDI%' THEN 'Hy-Vee #3 BDI'
           WHEN store_name ILIKE 'HY-VEE WINE AND SPIRITS%IOWA CITY%'
             THEN 'Hy-Vee Iowa City'
           WHEN store_name ILIKE 'COSTCO WHOLESALE #788%' THEN 'Costco WDM'
           WHEN store_name ILIKE 'SAM''S CLUB 8162%' THEN 'Sam''s Club CR'
           WHEN store_name ILIKE 'SAM''S CLUB 6344%' THEN 'Sam''s Club WH'
           WHEN store_name ILIKE 'SAM''S CLUB 8238%' THEN 'Sam''s Club Dav'
           WHEN store_name ILIKE 'CENTRAL CITY 2%' THEN 'Central City 2'
           WHEN store_name ILIKE 'BENZ DISTRIBUTING%' THEN 'Benz Distributing'
           WHEN store_name ILIKE 'WILKIE LIQUORS%' THEN 'Wilkie Liquors'
           WHEN store_name ILIKE 'I-80 LIQUOR%' THEN 'I-80 Liquor'
           ELSE upper(trim(store_name))
         END AS store,
         bottle_volume_ml,
         sale_dollars
  FROM google.iowa_liquor_sales.sales
)
SELECT store,
       round(sum(sale_dollars) FILTER (bottle_volume_ml = 1000) / 1e6, 1) AS "1 L (bar)",
       round(sum(sale_dollars) FILTER (bottle_volume_ml = 1750) / 1e6, 1)
         AS "1.75 L (handle)",
       round(sum(sale_dollars) FILTER (bottle_volume_ml NOT IN (1000, 1750)) / 1e6, 1)
         AS "Other sizes"
FROM cleaned
GROUP BY store
ORDER BY sum(sale_dollars) DESC
LIMIT 10;

/* md
Across the map, **Polk County (Des Moines) accounts for 22.9% of the state's $5.06B total**, ahead of Linn (Cedar Rapids), Scott (Quad Cities) and Johnson (Iowa City). And although Iowa has 99 counties, the table lists **100**: two stray 2018 rows belong to an event company in El Paso County, Colorado.
*/
;

-- @counties [Top 8 Iowa counties by wholesale dollars, plus the stray 100th county]
WITH by_county AS (
  SELECT upper(trim(county)) AS county,
         sum(bottles_sold) AS bottles,
         round(sum(sale_dollars) / 1e6, 2) AS "sales, $M",
         round(100.0 * sum(sale_dollars) / sum(sum(sale_dollars)) OVER (), 1) AS "share, %"
  FROM google.iowa_liquor_sales.sales
  WHERE county IS NOT NULL
  GROUP BY ALL
)
SELECT county, bottles, "sales, $M", "share, %"
FROM by_county
QUALIFY row_number() OVER (ORDER BY "sales, $M" DESC) <= 8
     OR county = 'EL PASO'
ORDER BY "sales, $M" DESC;

/* md
## 7. Follow a brand

Pick a brand below to trace its 14-year arc and bottle-size mix. Switch between `Tito's` (led by 1.75 L handles at $88.11M and 1 L bar bottles at $76.64M), `Fireball` (where 50 ml and 100 ml minis make up over a third of dollars) and `Black Velvet` (dominated by 1.75-liter handles).
*/
;

/* input
name: brand
label: Brand
type: dropdown
options: [Tito's, Fireball, Crown Royal, Black Velvet, Captain Morgan, Jack Daniel's, Hawkeye, Jameson, Hennessy, Patron]
default: Tito's
*/
;

-- @brand_trend [Selected brand: annual wholesale sales in $M, 2012 to 2025]
-- line { x: "year", y: "sales, $M", yFormat: "$,.1f" }
SELECT date_trunc('year', date)::date AS year,
       round(sum(sale_dollars) / 1e6, 2) AS "sales, $M"
FROM google.iowa_liquor_sales.sales
WHERE date < '2026-01-01'
  AND upper(item_description) LIKE CASE {{brand}}
    WHEN 'Tito''s' THEN 'TITO%'
    WHEN 'Fireball' THEN 'FIREBALL%'
    WHEN 'Crown Royal' THEN 'CROWN ROYAL%'
    WHEN 'Black Velvet' THEN 'BLACK VELVET%'
    WHEN 'Captain Morgan' THEN 'CAPTAIN MORGAN%'
    WHEN 'Jack Daniel''s' THEN 'JACK DANIEL%'
    WHEN 'Hawkeye' THEN 'HAWKEYE%'
    WHEN 'Jameson' THEN 'JAMESON%'
    WHEN 'Hennessy' THEN 'HENNESSY%'
    WHEN 'Patron' THEN 'PATRON%'
  END
GROUP BY ALL
ORDER BY year;

-- @brand_sizes [Selected brand: share of wholesale dollars by bottle size, all years]
-- donut { x: "size", y: "sales, $M" }
SELECT CASE
         WHEN bottle_volume_ml <= 200 THEN bottle_volume_ml::varchar || ' ml'
         WHEN bottle_volume_ml = 375 THEN '375 ml'
         WHEN bottle_volume_ml = 750 THEN '750 ml'
         WHEN bottle_volume_ml = 1000 THEN '1 L'
         WHEN bottle_volume_ml = 1750 THEN '1.75 L'
         ELSE 'Other'
       END AS size,
       round(sum(sale_dollars) / 1e6, 2) AS "sales, $M"
FROM google.iowa_liquor_sales.sales
WHERE upper(item_description) LIKE CASE {{brand}}
    WHEN 'Tito''s' THEN 'TITO%'
    WHEN 'Fireball' THEN 'FIREBALL%'
    WHEN 'Crown Royal' THEN 'CROWN ROYAL%'
    WHEN 'Black Velvet' THEN 'BLACK VELVET%'
    WHEN 'Captain Morgan' THEN 'CAPTAIN MORGAN%'
    WHEN 'Jack Daniel''s' THEN 'JACK DANIEL%'
    WHEN 'Hawkeye' THEN 'HAWKEYE%'
    WHEN 'Jameson' THEN 'JAMESON%'
    WHEN 'Hennessy' THEN 'HENNESSY%'
    WHEN 'Patron' THEN 'PATRON%'
  END
GROUP BY ALL
ORDER BY "sales, $M" DESC;

/* md
**Try next:** flip the brand dropdown above to `Fireball` or `Black Velvet`, or change `2024` in the calendar heatmap to `2020` to see the spring stocking surge.

Data: [Iowa Alcoholic Beverages Division](https://data.iowa.gov/Sales-Distribution/Iowa-Liquor-Sales/m3tr-qhgy), published as an Iceberg table by Google.
*/
;
