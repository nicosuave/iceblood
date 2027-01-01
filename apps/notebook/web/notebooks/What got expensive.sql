/* md
# What got expensive

Every month the Bureau of Labor Statistics sends price collectors into stores, hospitals and websites to track **400 goods and services** across **58 areas** of the United States. This table holds 939,014 rows of the Consumer Price Index for All Urban Consumers (`CPI-U`), from January 1997 to December 2021.

Two quirks sit inside the table before you run a single query. Half-yearly averages (`periodicity_code = 'S'`) and annual averages (`period = 'M13'`) live alongside the monthly rows (`M01` to `M12`), and monthly rows for the national average carry `area_code = '0'` while half-yearly rows use `'0000'`. Because items start from different base periods, we index each one to its first month.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @headline [US consumer prices, January 1997 to December 2021]
-- metric { y: ["items tracked", "25-year rise %", "1997 dollar in 2021", "Dec 2021 inflation %"] }
SELECT count(DISTINCT item_code) AS "items tracked",
       round(100.0 * (arg_max(value, date) FILTER (item_code = 'SA0')
         - arg_min(value, date) FILTER (item_code = 'SA0'))
         / arg_min(value, date) FILTER (item_code = 'SA0'), 1) AS "25-year rise %",
       round(arg_min(value, date) FILTER (item_code = 'SA0')
         / arg_max(value, date) FILTER (item_code = 'SA0'), 2) AS "1997 dollar in 2021",
       round(100.0 * (max(value) FILTER (item_code = 'SA0' AND date = DATE '2021-12-01')
         / max(value) FILTER (item_code = 'SA0' AND date = DATE '2020-12-01') - 1), 1)
         AS "Dec 2021 inflation %"
FROM google.bls.cpi_u
WHERE area_code = '0' AND seasonal_code = 'U' AND periodicity_code = 'R'
  AND period BETWEEN 'M01' AND 'M12';

-- @dollar [What a January 1997 dollar buys each month, 1997 to 2021]
-- area { x: "month", y: "purchasing power", yFormat: "$.2f", yLabel: "1997 dollars" }
SELECT date AS month,
       round(first(value) OVER (ORDER BY date) / value, 3) AS "purchasing power"
FROM google.bls.cpi_u
WHERE series_id = 'CUUR0000SA0' AND period BETWEEN 'M01' AND 'M12'
ORDER BY month;

/* md
Overall consumer prices rose **75.2%** in 25 years, shrinking a January 1997 dollar to **57 cents** by December 2021. The line bends upward only once, during the 2009 deflation after oil prices collapsed, then drops sharply in 2021.

## 1. Two economies in one basket

The headline index hides a deep split. **Services and heavily taxed goods tripled or quintupled while manufactured electronics collapsed.** Tobacco rose 453.3% (pushed by the 1998 settlement and federal tax increases), hospital services rose 263.9%, and college tuition rose 209.8%. Meanwhile televisions fell 97.8% in quality-adjusted terms, where the BLS adjusts for sharper, larger screens.
*/
;

-- @split [Six items indexed to January 1997 = 100, monthly 1997 to 2021]
-- line { x: "month", y: "index", color: "item", references: [{ axis: "y", value: 100, label: "Jan 1997" }] }
SELECT date AS month,
       CASE item_code
         WHEN 'SEGA' THEN 'Tobacco'
         WHEN 'SEMD01' THEN 'Hospital services'
         WHEN 'SEEB01' THEN 'College tuition'
         WHEN 'SA0' THEN 'All items'
         WHEN 'SAA' THEN 'Apparel'
         WHEN 'SERA01' THEN 'Televisions'
       END AS item,
       round(100.0 * value
         / first(value) OVER (PARTITION BY item_code ORDER BY date), 1) AS index
FROM google.bls.cpi_u
WHERE series_id IN ('CUUR0000SEGA', 'CUUR0000SEMD01', 'CUUR0000SEEB01',
                    'CUUR0000SA0', 'CUUR0000SAA', 'CUUR0000SERA01')
  AND period BETWEEN 'M01' AND 'M12'
ORDER BY item, month;

/* md
Rank every concrete item that runs the full 300 months from January 1997 to December 2021, skipping broad parent categories so nothing is counted twice. **The big risers are tobacco, hospitals, schools and fuel;
the big fallers are electronics, toys and household goods.** Computers are missing from this ranking only because their series starts in December 1997, since when they fell 96.5%.
*/
;

-- @extremes [Six biggest risers and fallers, % change Jan 1997 to Dec 2021]
-- bar { x: "item", y: "change %", sort: "none", labels: "change %" }
WITH full_items AS (
  SELECT item_code, item_name,
         round(100.0 * (arg_max(value, date) - arg_min(value, date))
           / arg_min(value, date), 1) AS change_pct
  FROM google.bls.cpi_u
  WHERE area_code = '0' AND seasonal_code = 'U' AND periodicity_code = 'R'
    AND period BETWEEN 'M01' AND 'M12'
    AND item_code IN (
      'SEGA', 'SEMD01', 'SEEB02', 'SS47021', 'SEEB01', 'SEHE01',
      'SERA01', 'SERE01', 'SERA05', 'SEHL01', 'SERD01', 'SERC02'
    )
  GROUP BY ALL
)
SELECT CASE item_code
         WHEN 'SEGA' THEN 'Tobacco'
         WHEN 'SEMD01' THEN 'Hospital services'
         WHEN 'SEEB02' THEN 'K-12 tuition'
         WHEN 'SS47021' THEN 'Motor oil & fluids'
         WHEN 'SEEB01' THEN 'College tuition'
         WHEN 'SEHE01' THEN 'Fuel oil'
         WHEN 'SERC02' THEN 'Sports equipment'
         WHEN 'SERD01' THEN 'Photo equipment'
         WHEN 'SEHL01' THEN 'Clocks & lamps'
         WHEN 'SERA05' THEN 'Audio equipment'
         WHEN 'SERE01' THEN 'Toys'
         WHEN 'SERA01' THEN 'Televisions'
       END AS item,
       change_pct AS "change %"
FROM full_items
ORDER BY change_pct DESC;

/* md
## 2. Twenty-five years of inflation, month by month

A heatmap of the 12-month inflation rate lays out a quarter century in one grid. Most of the 2010s sit in a quiet band between 1% and 3%. Two eras stand out: the **2008 oil peak (+5.6% in July)** followed by **2009 deflation (-2.1% in July)**, and the surge across **2021 that ends at 7.0% in December**.
*/
;

-- @inflation_map [Year-over-year inflation rate of All items in %, 1998 to 2021]
-- heatmap { x: "month", y: "year", value: "inflation %" }
WITH yoy AS (
  SELECT year::varchar AS year,
         strftime(date, '%m %b') AS month,
         round(100.0 * (value - lag(value, 12) OVER (ORDER BY date))
           / lag(value, 12) OVER (ORDER BY date), 2) AS inflation
  FROM google.bls.cpi_u
  WHERE series_id = 'CUUR0000SA0' AND period BETWEEN 'M01' AND 'M12'
)
SELECT year, month, inflation AS "inflation %"
FROM yoy
WHERE inflation IS NOT NULL
ORDER BY year, month;

/* md
## 3. The wild ones: shocks versus seasons

Some items barely move from one month to the next, while others swing by double digits. Plotting all 299 monthly percent changes as box plots separates calm items like rent from wild ones like **gasoline, eggs, lettuce, tomatoes, and women's dresses**. Rent sits in a razor-thin band; gasoline and produce fling outliers far beyond their boxes.
*/
;

-- @volatility [Monthly % price change distribution for eight items, 1997 to 2021]
-- box { x: "item", y: "monthly change %", orientation: "horizontal" }
WITH changes AS (
  SELECT CASE item_code
           WHEN 'SEFL02' THEN 'Lettuce'
           WHEN 'SEFL03' THEN 'Tomatoes'
           WHEN 'SEAC02' THEN 'Women''s dresses'
           WHEN 'SETB01' THEN 'Gasoline'
           WHEN 'SEFH' THEN 'Eggs'
           WHEN 'SEEB01' THEN 'College tuition'
           WHEN 'SEHA' THEN 'Rent'
           WHEN 'SA0' THEN 'All items'
         END AS item,
         round(100.0 * (value - lag(value) OVER (PARTITION BY item_code ORDER BY date))
           / lag(value) OVER (PARTITION BY item_code ORDER BY date), 2) AS mom
  FROM google.bls.cpi_u
  WHERE series_id IN (
    'CUUR0000SEFL02', 'CUUR0000SEFL03', 'CUUR0000SEAC02', 'CUUR0000SETB01',
    'CUUR0000SEFH', 'CUUR0000SEEB01', 'CUUR0000SEHA', 'CUUR0000SA0'
  ) AND period BETWEEN 'M01' AND 'M12'
)
SELECT item, mom AS "monthly change %"
FROM changes
WHERE mom IS NOT NULL
ORDER BY item;

/* md
`QUALIFY` picks the two sharpest single-month moves for six shock-prone items. Real events show up right on their calendar dates: **the November and December 2008 oil crash (-30.8% and -20.7% for gasoline)**, **the June 2015 avian flu outbreak (+17.8% for eggs)**, **April 2020 lockdowns (+15.0% for eggs, -17.6% for car rentals)**, **the 1998 tobacco settlement (+17.7% in December 1998)**, and **the spring 2021 used-car surge (+10.8% in June and +9.6% in April)**.
*/
;

-- @shocks [Two sharpest single-month moves per item, 1997 to 2021]
WITH changes AS (
  SELECT item_code, item_name, date AS month,
         round(100.0 * (value - lag(value) OVER (PARTITION BY item_code ORDER BY date))
           / lag(value) OVER (PARTITION BY item_code ORDER BY date), 1) AS mom
  FROM google.bls.cpi_u
  WHERE series_id IN (
    'CUUR0000SETB01', 'CUUR0000SEFH', 'CUUR0000SETA04',
    'CUUR0000SETA02', 'CUUR0000SEGA', 'CUUR0000SEFL03'
  ) AND period BETWEEN 'M01' AND 'M12'
)
SELECT item_name AS item, month, mom AS "monthly change %"
FROM changes
WHERE mom IS NOT NULL
QUALIFY row_number() OVER (PARTITION BY item_code ORDER BY abs(mom) DESC) <= 2
ORDER BY abs(mom) DESC;

/* md
## 4. The calendar inside the prices

Not all big monthly swings are surprises. Averaging the unadjusted monthly changes by calendar month exposes clockwork habits hidden inside the basket. **Women's dresses surge every spring and autumn when new collections land, then drop on clearance in January, July, and December.** Apples climb through summer until the autumn harvest knocks 5.6% off in October, gasoline rises every spring, and college tuition sits near zero all year before jumping in August and September.
*/
;

-- @seasons [Average monthly % change by calendar month, unadjusted 1997 to 2021]
-- line { x: "month", y: "avg change %", color: "item", references: [{ axis: "y", value: 0 }] }
WITH changes AS (
  SELECT CASE item_code
           WHEN 'SEAC02' THEN 'Women''s dresses'
           WHEN 'SEFK01' THEN 'Apples'
           WHEN 'SEFL03' THEN 'Tomatoes'
           WHEN 'SETB01' THEN 'Gasoline'
           WHEN 'SEEB01' THEN 'College tuition'
           WHEN 'SEFH' THEN 'Eggs'
         END AS item,
         month(date) AS mo,
         strftime(date, '%m %b') AS month,
         100.0 * (value - lag(value) OVER (PARTITION BY item_code ORDER BY date))
         / lag(value) OVER (PARTITION BY item_code ORDER BY date) AS mom
  FROM google.bls.cpi_u
  WHERE series_id IN (
    'CUUR0000SEAC02', 'CUUR0000SEFK01', 'CUUR0000SEFL03',
    'CUUR0000SETB01', 'CUUR0000SEEB01', 'CUUR0000SEFH'
  ) AND period BETWEEN 'M01' AND 'M12'
)
SELECT month, item, round(avg(mom), 2) AS "avg change %"
FROM changes
WHERE mom IS NOT NULL
GROUP BY mo, month, item
ORDER BY mo, item;

/* md
## 5. 2021: the year wheels went wild

The inflation wave of 2021 began in transportation. Indexing to January 2020 shows **car rentals plunging to 74.6 in May 2020 and then soaring to 182.8 in July 2021**, more than double their pandemic low. **Used cars finished December 2021 at 152.3 (+52.3% above January 2020)** while new vehicles rose 13.2% and all items rose 8.1%.
*/
;

-- @cars_2021 [Transportation items indexed to January 2020 = 100, 2020 to 2021]
-- line { x: "month", y: "index", color: "item", references: [{ axis: "y", value: 100, label: "Jan 2020" }] }
SELECT date AS month,
       CASE item_code
         WHEN 'SETA04' THEN 'Car rentals'
         WHEN 'SETA02' THEN 'Used cars'
         WHEN 'SETB01' THEN 'Gasoline'
         WHEN 'SETA01' THEN 'New vehicles'
         WHEN 'SA0' THEN 'All items'
       END AS item,
       round(100.0 * value
         / first(value) OVER (PARTITION BY item_code ORDER BY date), 1) AS index
FROM google.bls.cpi_u
WHERE series_id IN (
  'CUUR0000SETA04', 'CUUR0000SETA02', 'CUUR0000SETB01',
  'CUUR0000SETA01', 'CUUR0000SA0'
) AND period BETWEEN 'M01' AND 'M12' AND year >= 2020
ORDER BY item, month;

/* md
A control chart of monthly changes in used cars makes the break unmistakable. For four years almost every month sits inside narrow bands around zero. Then **three consecutive months in spring 2021 (April +9.6%, May +6.5%, June +10.8%)** blow clean past the upper three-sigma limit.
*/
;

-- @used_cars_control [Used cars monthly % change, 2016 to 2021, with 3-sigma limits]
-- control { x: "month", y: "monthly change %" }
WITH changes AS (
  SELECT date AS month,
         round(100.0 * (value - lag(value) OVER (ORDER BY date))
           / lag(value) OVER (ORDER BY date), 2) AS mom
  FROM google.bls.cpi_u
  WHERE series_id = 'CUUR0000SETA02' AND period BETWEEN 'M01' AND 'M12' AND year >= 2015
)
SELECT month, mom AS "monthly change %"
FROM changes
WHERE month >= DATE '2016-01-01'
ORDER BY month;

/* md
## 6. Same country, different inflation

Only New York, Los Angeles, and Chicago are priced every month in this table; the other major metros are priced every second month, and several metros only start in late 2017 after the BLS redrew area boundaries. Comparing full-year averages of monthly rows from 1998 to 2021 keeps every metro on the same footing. **Coastal cities outpaced the 66.2% national average, led by San Francisco (+87.4%) and Los Angeles (+78.3%), while Chicago (+54.1%) and Detroit (+55.6%) trailed well behind.**
*/
;

-- @cities [Consumer price rise by metro area, 1998 to 2021 avg, % vs US average]
-- bullet { x: "city", y: "rise %", target: "US average", sort: "none" }
WITH yearly AS (
  SELECT area_code, year, avg(value) AS avg_v
  FROM google.bls.cpi_u
  WHERE series_id IN (
    'CUUR0000SA0', 'CUURS49BSA0', 'CUURS49ASA0', 'CUURS49DSA0', 'CUURS35BSA0',
    'CUURS11ASA0', 'CUURS12ASA0', 'CUURS35ASA0', 'CUURS37ASA0',
    'CUURS37BSA0', 'CUURS12BSA0', 'CUURS23BSA0', 'CUURS23ASA0'
  ) AND period BETWEEN 'M01' AND 'M12' AND year IN (1998, 2021)
  GROUP BY ALL
), rises AS (
  SELECT area_code,
         round(100.0 * (max(avg_v) FILTER (year = 2021)
           - max(avg_v) FILTER (year = 1998))
           / max(avg_v) FILTER (year = 1998), 1) AS rise
  FROM yearly
  GROUP BY ALL
)
SELECT CASE area_code
         WHEN 'S49B' THEN 'San Francisco'
         WHEN 'S49A' THEN 'Los Angeles'
         WHEN 'S49D' THEN 'Seattle'
         WHEN 'S35B' THEN 'Miami'
         WHEN 'S11A' THEN 'Boston'
         WHEN 'S12A' THEN 'New York'
         WHEN 'S35A' THEN 'Washington, DC'
         WHEN 'S37A' THEN 'Dallas'
         WHEN 'S37B' THEN 'Houston'
         WHEN 'S12B' THEN 'Philadelphia'
         WHEN 'S23B' THEN 'Detroit'
         WHEN 'S23A' THEN 'Chicago'
       END AS city,
       rise AS "rise %",
       (SELECT rise FROM rises WHERE area_code = '0') AS "US average"
FROM rises
WHERE area_code <> '0'
ORDER BY rise DESC;

/* md
## 7. Inspect any item yourself

Pick an item below to compare its 25-year path against the overall basket and see how wildly its prices move from one month to the next. Notice how eggs stay near the headline index over 25 years yet produce a wide histogram of monthly jumps and drops.
*/
;

/* input
name: item
label: Item
type: dropdown
options: [Eggs, Gasoline (all types), Used cars and trucks, Car and truck rental, College tuition and fees, Hospital services, Rent of primary residence, Televisions, Tobacco and smoking products, Coffee, Bananas, Airline fares, Day care and preschool, Apples]
default: Eggs
*/
;

-- @pick_path [Selected item vs All items, first month = 100]
-- line { x: "month", y: "index", color: "item", references: [{ axis: "y", value: 100 }] }
SELECT date AS month, item_name AS item,
       round(100.0 * value
         / first(value) OVER (PARTITION BY item_code ORDER BY date), 1) AS index
FROM google.bls.cpi_u
WHERE area_code = '0' AND seasonal_code = 'U' AND periodicity_code = 'R'
  AND period BETWEEN 'M01' AND 'M12'
  AND item_name IN ({{item}}, 'All items')
ORDER BY item, month;

-- @pick_hist [Distribution of monthly % price changes for selected item]
-- histogram { x: "monthly change %", bins: 25 }
WITH changes AS (
  SELECT round(100.0 * (value - lag(value) OVER (ORDER BY date))
           / lag(value) OVER (ORDER BY date), 2) AS mom
  FROM google.bls.cpi_u
  WHERE area_code = '0' AND seasonal_code = 'U' AND periodicity_code = 'R'
    AND period BETWEEN 'M01' AND 'M12'
    AND item_name = {{item}}
)
SELECT mom AS "monthly change %"
FROM changes
WHERE mom IS NOT NULL;

/* md
**Try next:** switch the dropdown to `Televisions`, `College tuition and fees`, or `Car and truck rental`, or replace `year >= 2020` with `year >= 2005` in the transportation chart to compare 2021 with the 2008 oil spike.

Data: [U.S. Bureau of Labor Statistics CPI-U](https://www.bls.gov/cpi/), published as an Iceberg table by Google.
*/
;
