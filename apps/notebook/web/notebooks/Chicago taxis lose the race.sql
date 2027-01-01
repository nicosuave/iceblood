/* md
# Chicago taxis lose the race

Between 2013 and 2023, Chicago's licensed cabs logged **213 million rides** in the city's public trip ledger. From 2014 to 2023 the fleet more than halved, from 7,780 cabs to 3,405, trips of two miles or less fell by 87%, and the airport queue became the lifeline of the industry.

This one is heavy, so nothing runs until you ask: the first two cells download about **470 MB**, the whole notebook 2.4 GB. Press **Run all** at the top, or run one cell with its button or *Ctrl* or *Cmd* and *Enter*.
*/
;

-- @totals [Eleven years of Chicago taxis in four numbers, 2013 to 2023]
-- metric { y: ["rides", "cash share %", "airport share %", "community areas"] }
SELECT count(*) AS rides,
       round(100.0 * count(*) FILTER (payment_type = 'Cash') / count(*), 1)
         AS "cash share %",
       round(100.0 * count(*) FILTER (
         pickup_community_area IN (76, 56) OR dropoff_community_area IN (76, 56)
       ) / count(*), 1) AS "airport share %",
       count(DISTINCT pickup_community_area) AS "community areas"
FROM google.chicago_taxi_trips.taxi_trips;

/* md
## 1. From 37.4 million to 55,614 in a month

Rides peaked in **2014 at 37.4 million** (3.51 million in October alone), then slid every single year long before 2020. It looks like ride-hailing apps pulled away the bulk of everyday city trips: by 2019, taxis were already down to less than half their 2014 volume.

One spike breaks the smooth slide: **May 2019 jumps to 2.94 million rows**, nearly double April and June. Checking `unique_key` shows why: most trips of May 2019 were **loaded twice** into the table, adding 1.41 million duplicate rows. Then in **April 2020**, rides fell to **55,614**, and the recovery since has plateaued around 550,000 to 625,000 rides a month.
*/
;

-- @by_month [Chicago taxi rides per month, 2013 to 2023]
-- area { x: "month", y: "rides" }
SELECT date_trunc('month', trip_start_timestamp)::date AS month, count(*) AS rides
FROM google.chicago_taxi_trips.taxi_trips
GROUP BY ALL
ORDER BY month;

/* md
## 2. Twice the fare, twice the distance

Fewer rides did not mean cheaper rides. Compare one October with the next: the **average bill doubled** from $13.93 in 2013 to **$29.57 in 2023**, while the average meter fare climbed from $12.14 to **$23.65**. Over the same span the average trip stretched from 3.5 miles to **7.7 miles**.
*/
;

-- @fares [Average meter fare and total bill per ride, each October, 2013 to 2023]
-- line { x: "year", y: ["avg fare $", "avg total $"], yFormat: "$.2f" }
SELECT date_trunc('year', trip_start_timestamp)::date AS year,
       round(avg(fare) FILTER (fare BETWEEN 0.01 AND 500), 2) AS "avg fare $",
       round(avg(trip_total) FILTER (trip_total BETWEEN 0.01 AND 500), 2)
         AS "avg total $",
       round(avg(trip_miles) FILTER (trip_miles BETWEEN 0.01 AND 200), 2)
         AS "avg miles"
FROM google.chicago_taxi_trips.taxi_trips
WHERE month(trip_start_timestamp) = 10
GROUP BY ALL
ORDER BY year;

/* md
## 3. Cash loses its crown

**Cash stayed ahead of credit cards all the way through 2021**, falling from 68.7% in 2013 to 30.0% in 2023. Credit cards finally took the lead in 2022 (40.7% in 2023), while **Mobile** app payments reached 14.8% and **Other** (mostly the code `Prcard`, 10.0% in 2023) grew to 14.5%.
*/
;

-- @yearly_share [Share of rides by payment type in %, 2013 to 2023]
-- area { x: "year", y: ["Cash %", "Card %", "Mobile %", "Other %"] }
SELECT date_trunc('year', trip_start_timestamp)::date AS year,
       round(100.0 * count(*) FILTER (payment_type = 'Cash') / count(*), 1)
         AS "Cash %",
       round(100.0 * count(*) FILTER (payment_type = 'Credit Card') / count(*), 1)
         AS "Card %",
       round(100.0 * count(*) FILTER (payment_type = 'Mobile') / count(*), 1)
         AS "Mobile %",
       round(100.0 * count(*) FILTER (
         payment_type NOT IN ('Cash', 'Credit Card', 'Mobile')
       ) / count(*), 1) AS "Other %",
       round(100.0 * count(*) FILTER (
         pickup_community_area = 76 OR dropoff_community_area = 76
       ) / count(*), 1) AS "O'Hare %",
       round(100.0 * count(*) FILTER (
         pickup_community_area = 56 OR dropoff_community_area = 56
       ) / count(*), 1) AS "Midway %"
FROM google.chicago_taxi_trips.taxi_trips
GROUP BY ALL
ORDER BY year;

/* md
## 4. The airports kept the cabs alive

Why did average fares and trip lengths double? Look at the two airport community areas: **76 is O'Hare** and **56 is Garfield Ridge (Midway)**. Together they grew from **8.4% of rides in 2013 to 29.4% in 2023** (O'Hare alone at 24.6%). It looks like ride-hailing apps took the short neighborhood hops in Lincoln Park, Lake View, and West Town, leaving taxis heavily concentrated on long airport runs.
*/
;

-- @airport_shift [Share of rides touching O'Hare (76) or Midway (56) in %, 2013 to 2023]
-- area { x: "year", y: ["O'Hare %", "Midway %"] }
-- dataset: yearly_share
;

/* md
Sample 5,000 rides from the last quarter of 2023 across Chicago's five busiest pickup zones and the fare gap jumps off the page. **Near North Side (8) and the Loop (32) center around $9**, while **Midway (56) sits near $33** and **O'Hare (76) near $42**.
*/
;

-- @airports_2023 [Meter fare distribution by pickup area, 5,000 sampled rides, Q4 2023]
-- box { x: "area", y: "fare", yLabel: "Meter fare ($)" }
SELECT area, fare
FROM (
  SELECT CASE pickup_community_area
           WHEN 76 THEN 'O''Hare (76)'
           WHEN 56 THEN 'Midway (56)'
           WHEN 8 THEN 'Near North (8)'
           WHEN 32 THEN 'Loop (32)'
           WHEN 6 THEN 'Lake View (6)'
         END AS area,
         fare
  FROM google.chicago_taxi_trips.taxi_trips
  WHERE trip_start_timestamp >= '2023-10-01'
    AND pickup_community_area IN (76, 56, 8, 32, 6)
    AND fare BETWEEN 3 AND 90
) USING SAMPLE reservoir(5000 ROWS) REPEATABLE (7);

/* md
## 5. Companies that vanished and appeared

The company roster turned over completely. Before 2017, **33.6 million rows had no company name at all**, which stopped after 2016 as reporting tightened. Even **Flash Cab** has zero named rows in 2015 (it looks like its trips landed in that missing bucket) before returning at 14.0% in 2016. Old giants like **Yellow Cab** (peaking at 9.9% in 2015, gone after 2019) and **Dispatch Taxi Affiliation** (10.7% in 2013, gone after 2018) faded away, while **Sun Taxi** and **City Service** arrived in 2016 and climbed into the top four.
*/
;

-- @companies [Share in % and yearly rank of six major companies, 2013 to 2023]
-- line { x: "year", y: "share %", color: "company" }
WITH yr_co AS (
  SELECT date_trunc('year', trip_start_timestamp)::date AS year, company,
         count(*) AS rides
  FROM google.chicago_taxi_trips.taxi_trips
  GROUP BY ALL
), ranked AS (
  SELECT year, company, rides,
         round(100.0 * rides / sum(rides) OVER (PARTITION BY year), 1) AS "share %",
         rank() OVER (PARTITION BY year ORDER BY rides DESC) AS rank
  FROM yr_co
)
SELECT year,
       CASE company
         WHEN 'Taxi Affiliation Services' THEN 'Taxi Affiliation'
         WHEN 'Dispatch Taxi Affiliation' THEN 'Dispatch Taxi'
         ELSE company
       END AS company,
       "share %", rank
FROM ranked
WHERE company IN ('Flash Cab', 'Taxi Affiliation Services', 'Yellow Cab',
                  'Dispatch Taxi Affiliation', 'Sun Taxi', 'City Service')
ORDER BY year, company;

/* md
By 2023, **Flash Cab (19.4%)** edged past **Taxi Affiliation Services (19.1%)** for first place. Look closely at the top twelve and you also catch messy strings: **`Taxicab Insurance Agency Llc`** (#5, 9.5%) and **`Taxicab Insurance Agency, LLC`** (#12, 2.0%) count as two separate companies, and Blue Ribbon Taxi Association lost the `Inc.` in its name during 2022.
*/
;

-- @co_2023 [Top 12 taxi companies by rides in 2023]
-- bar { x: "company", y: "rides", sort: "none" }
WITH top_co AS (
  SELECT coalesce(company, '(missing)') AS raw_name, count(*) AS rides,
         round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS "share %"
  FROM google.chicago_taxi_trips.taxi_trips
  WHERE trip_start_timestamp >= '2023-01-01'
  GROUP BY ALL
  ORDER BY rides DESC
  LIMIT 12
)
SELECT CASE raw_name
         WHEN 'Taxi Affiliation Services' THEN 'Taxi Affiliation'
         WHEN 'Taxicab Insurance Agency Llc' THEN 'Taxicab Ins. Agency Llc'
         WHEN 'Taxicab Insurance Agency, LLC' THEN 'Taxicab Ins. Agency, LLC'
         WHEN 'Blue Ribbon Taxi Association' THEN 'Blue Ribbon Taxi'
         WHEN 'Star North Taxi Management Llc' THEN 'Star North Taxi'
         ELSE raw_name
       END AS company,
       rides, "share %"
FROM top_co
ORDER BY rides DESC;

/* md
## 6. The 15-minute clock

To protect rider privacy, Chicago rounds every `trip_start_timestamp` and `trip_end_timestamp` to the nearest **15 minutes**. Plot Q4 2023 rides by minute of the hour and **only four bars exist: 0, 15, 30, and 45**. Yet `trip_seconds` stays exact to the second for 73% of rides, and about 242,000 pickups in 2023 have `NULL` community area because they began outside the city or because the area is withheld for privacy.
*/
;

-- @rounded [Rides by minute of the hour, Q4 2023 (15-minute rounding)]
-- bar { x: "minute", y: "rides", xLabel: "Minute of the hour" }
SELECT minute(trip_start_timestamp) AS minute, count(*) AS rides
FROM google.chicago_taxi_trips.taxi_trips
WHERE trip_start_timestamp >= '2023-10-01'
GROUP BY ALL
ORDER BY minute;

/* md
## 7. A weekday, daytime city

Count 2023 rides by weekday and hour and Chicago looks very different from a late-night party town. Demand builds on **Tuesday through Friday afternoons**, peaking between **4 PM and 6 PM**, while Saturday and Sunday stay noticeably lighter and 3 AM is the quietest hour of the week.
*/
;

-- @week [Rides by weekday and hour, 2023]
-- heatmap { x: "hour", y: "weekday", value: "rides" }
SELECT hour(trip_start_timestamp) AS hour,
       isodow(trip_start_timestamp) || ' ' || dayname(trip_start_timestamp)
         AS weekday,
       count(*) AS rides
FROM google.chicago_taxi_trips.taxi_trips
WHERE trip_start_timestamp >= '2023-01-01'
GROUP BY ALL
ORDER BY weekday, hour;

/* md
## 8. How Chicago tips

Cash tips are almost never logged (averaging $0.02), so card and mobile rides reveal tipping habits. On **Credit Card** rides in Q4 2023, tips spike cleanly at **15%, 20%, 25%, and 30%** of `fare + extras + tolls`, with secondary shoulders at 21% and 26% and nearly a third of rides leaving flat $2 to $5 tips. **Mobile** app rides peak even higher, at **25%** and **21%**.
*/
;

-- @tips [Tip % of pre-tip bill by payment type, share of rides in %, Q4 2023]
-- line { x: "pct", y: "share", color: "paid", xLabel: "Tip %", references: [{ axis: "x", value: 15, label: "15%" }, { axis: "x", value: 20, label: "20%" }, { axis: "x", value: 25, label: "25%" }, { axis: "x", value: 30, label: "30%" }] }
WITH t AS (
  SELECT payment_type AS paid,
         round(100.0 * tips / (fare + coalesce(extras, 0) + coalesce(tolls, 0)))::int
           AS pct
  FROM google.chicago_taxi_trips.taxi_trips
  WHERE trip_start_timestamp >= '2023-10-01'
    AND payment_type IN ('Credit Card', 'Mobile')
    AND fare > 0 AND tips >= 0
    AND tips / (fare + coalesce(extras, 0) + coalesce(tolls, 0)) BETWEEN 0 AND 0.35
)
SELECT pct, paid,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY paid), 2) AS share
FROM t
GROUP BY ALL
ORDER BY pct, paid;

/* md
## 9. The $9,999 taxi ride

Like any real ledger, 2023 hides impossible rows. The top fare hits **$9,999.75** with missing distance and duration, and the next seven are all zero-mile **Cash** trips lasting three minutes or less, including repeated sentinel-like figures such as **$6,666.66**.
*/
;

-- @strange [Top 8 highest-fare rows in 2023]
SELECT trip_start_timestamp::date AS day, trip_seconds AS secs,
       round(trip_miles, 1) AS miles, round(fare, 2) AS "fare $",
       payment_type AS paid, company
FROM google.chicago_taxi_trips.taxi_trips
WHERE trip_start_timestamp >= '2023-01-01' AND fare > 5000
ORDER BY fare DESC
LIMIT 8;

/* md
## 10. Pick a community area

Choose any of Chicago's eight busiest community areas below to inspect its 2023 clock and top destinations. At **O'Hare (76)**, pickups build all afternoon and peak at **7 PM and 8 PM** (over 116,000 rides each) as evening flights land, with **Near North Side (8)** (274,747 rides) and the **Loop (32)** (186,899 rides) leading all destinations.
*/
;

/* input
name: area
label: Pickup area
type: dropdown
options: ['76 O''Hare', '56 Midway (Garfield Ridge)', '8 Near North Side', '32 Loop', '28 Near West Side', '33 Near South Side', '6 Lake View', '7 Lincoln Park']
default: 76 O'Hare
*/
;

-- @area_clock [Pickups by hour of the day for the selected area, 2023]
-- radial { x: "hour", y: "rides" }
SELECT hour(trip_start_timestamp) AS hour, count(*) AS rides
FROM google.chicago_taxi_trips.taxi_trips
WHERE trip_start_timestamp >= '2023-01-01'
  AND pickup_community_area = split_part({{area}}, ' ', 1)::int
GROUP BY ALL
ORDER BY hour;

-- @area_dest [Top 8 dropoff areas from the selected pickup area, 2023]
-- bar { x: "destination", y: "rides", sort: "none" }
SELECT CASE dropoff_community_area
         WHEN 8 THEN 'Near North (8)'
         WHEN 32 THEN 'Loop (32)'
         WHEN 28 THEN 'Near West (28)'
         WHEN 76 THEN 'O''Hare (76)'
         WHEN 56 THEN 'Midway (56)'
         WHEN 6 THEN 'Lake View (6)'
         WHEN 7 THEN 'Lincoln Park (7)'
         WHEN 33 THEN 'Near South (33)'
         WHEN 24 THEN 'West Town (24)'
         WHEN 3 THEN 'Uptown (3)'
         WHEN 77 THEN 'Edgewater (77)'
         WHEN 2 THEN 'West Ridge (2)'
         WHEN 41 THEN 'Hyde Park (41)'
         ELSE 'Area ' || dropoff_community_area::varchar
       END AS destination,
       count(*) AS rides
FROM google.chicago_taxi_trips.taxi_trips
WHERE trip_start_timestamp >= '2023-01-01'
  AND pickup_community_area = split_part({{area}}, ' ', 1)::int
  AND dropoff_community_area IS NOT NULL
GROUP BY ALL
ORDER BY rides DESC
LIMIT 8;

/* md
**Try next:** switch the pickup area dropdown to **32 Loop** or **6 Lake View** to compare downtown and neighborhood clocks against O'Hare, or filter `@companies` to 2013 to 2016 to inspect the 33.6 million unnamed trips.

Data: [City of Chicago Taxi Trips](https://data.cityofchicago.org/Transportation/Taxi-Trips/wrvz-psew), published as a public Iceberg table by Google.
*/
;
