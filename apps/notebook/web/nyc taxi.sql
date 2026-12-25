/* md
# What 1.29 billion taxi rides remember

New York publishes every yellow cab ride. Google keeps them as a public **Iceberg table** of 1,293,069,366 rows: about 1,000 Parquet files, 17.6 GB, in a bucket anyone can read.

You are querying it now. There is **no server**: [iceblood](https://iceblood.org) runs in this tab as WebAssembly, plans with Iceberg's metadata, and fetches only the byte ranges a query needs. Every cell is live. Change one and press *Ctrl* or *Cmd* with *Enter*.
*/
;

/* md
## 1. A city stops

Five years of rides, a point per month. The query counts 279 million rows and opens **no data file**: year and month are partition columns, so the row counts in Iceberg's manifests are enough.
*/
;

-- @by_month [Yellow cab rides per month]
-- area { x: "month", y: "trips" }
SELECT make_date(data_file_year::int, data_file_month::int, 1) AS month, count(*) AS trips
FROM trips
WHERE data_file_year BETWEEN 2018 AND 2022 AND (data_file_year, data_file_month) <> (2022, 12)
GROUP BY ALL
ORDER BY ALL;

-- @aprils [Rides each April, against the year before]
-- metric { x: "april", y: "trips", compare: "before" }
SELECT 'April ' || data_file_year AS april, count(*) AS trips, lag(count(*)) OVER (ORDER BY data_file_year) AS before
FROM trips
WHERE data_file_month = 4 AND data_file_year BETWEEN 2018 AND 2022
GROUP BY data_file_year
ORDER BY data_file_year;

/* md
April 2020 had 238,090 rides, 3% of the year before. Zoom in on the month before that. Partition pruning leaves 17 data files of about a thousand, and of their 20 columns the query reads one. An `ASOF JOIN` gives each day the latest announcement.
*/
;

-- @march_2020 [March 2020, day by day]
-- bar { x: "day", y: "trips", color: "since" }
WITH days AS (
  SELECT pickup_datetime::date AS day, count(*) AS trips
  FROM trips
  WHERE data_file_year = 2020 AND data_file_month = 3
    AND pickup_datetime >= '2020-03-02' AND pickup_datetime < '2020-04-01'
  GROUP BY ALL
), news(date, since) AS (
  VALUES (DATE '2020-03-01', '1 First case'),
         (DATE '2020-03-07', '2 Emergency'),
         (DATE '2020-03-12', '3 Broadway dark'),
         (DATE '2020-03-16', '4 Schools closed'),
         (DATE '2020-03-22', '5 Stay at home')
)
SELECT day, since, trips
FROM days ASOF JOIN news ON days.day >= news.date
ORDER BY day;

/* md
How long did it fall without a break? That is a pattern over rows, which `MATCH_RECOGNIZE` describes like a regular expression: a top, then at least three days that are each lower than the one before.
*/
;

-- @streaks [Losing streaks of three days and more]
SELECT *, round(100.0 * (last_day - first_day) / first_day) AS "change %"
FROM (
  SELECT pickup_datetime::date AS day, count(*) AS trips
  FROM trips
  WHERE data_file_year = 2020 AND data_file_month = 3
    AND pickup_datetime >= '2020-03-02' AND pickup_datetime < '2020-04-01'
  GROUP BY ALL
) MATCH_RECOGNIZE (
  ORDER BY day
  MEASURES first(day) AS "from", last(day) AS "to", first(trips) AS first_day, last(trips) AS last_day
  PATTERN (top lower{3,})
  DEFINE lower AS trips < prev(trips)
);

/* md
## 2. Where the last cabs went

Compare each neighborhood's share of all pickups in the first full week of March with its share after the 22nd. The offices of Midtown and the theaters of Times Square drop out. Harlem triples and quadruples, and so do the blocks with the big hospitals: Kips Bay has **Bellevue and NYU Langone**, East Harlem South has **Mount Sinai**, and Lenox Hill East, with **Weill Cornell**, becomes the busiest pickup zone of the city.
*/
;

-- @neighborhoods [Share of all pickups in %: during the lockdown (bar) and before (line)]
-- bullet { x: "zone", y: "lockdown", target: "before", sort: "none" }
WITH zones(id, zone) AS (
  VALUES ('74', 'East Harlem North'), ('41', 'Central Harlem'), ('75', 'East Harlem South'), ('137', 'Kips Bay'),
         ('151', 'Manhattan Valley'), ('140', 'Lenox Hill East'), ('238', 'Upper West Side North'), ('263', 'Yorkville West'),
         ('48', 'Hell''s Kitchen'), ('186', 'Penn Station'), ('132', 'JFK Airport'), ('237', 'Upper East Side South'),
         ('162', 'Midtown East'), ('138', 'LaGuardia Airport'), ('230', 'Times Square'), ('161', 'Midtown Center')
), pickups AS (
  SELECT pickup_location_id AS id,
         count(*) FILTER (pickup_datetime BETWEEN '2020-03-02' AND '2020-03-09') AS first_week,
         count(*) FILTER (pickup_datetime >= '2020-03-23') AS last_days
  FROM trips
  WHERE data_file_year = 2020 AND data_file_month = 3
  GROUP BY ALL
), shares AS (
  SELECT id, 100 * first_week / sum(first_week) OVER () AS before,
         100 * last_days / sum(last_days) OVER () AS lockdown,
         rank() OVER (ORDER BY first_week DESC) AS rank_before, rank() OVER (ORDER BY last_days DESC) AS rank_lockdown
  FROM pickups
)
SELECT zone, round(before, 2) AS before, round(lockdown, 2) AS lockdown, round(lockdown / before, 1) AS factor,
       rank_before, rank_lockdown
FROM shares JOIN zones USING (id)
ORDER BY factor DESC;

/* md
## 3. Rush hour, without the rush

At five in the afternoon an average cab does 10.5 miles an hour, about the speed of a bicycle. Take away the traffic and it does 18.6. Before, cabs were that fast only between three and six in the *morning*.
*/
;

-- @speed [Average speed by hour of the day, miles per hour]
-- line { x: "hour", y: ["first week of March", "lockdown"], xLabel: "Hour of the day" }
SELECT hour(pickup_datetime) AS hour,
       round(3600 * sum(trip_distance) FILTER (pickup_datetime < '2020-03-08')
         / sum(epoch(dropoff_datetime - pickup_datetime)) FILTER (pickup_datetime < '2020-03-08'), 1) AS "first week of March",
       round(3600 * sum(trip_distance) FILTER (pickup_datetime >= '2020-03-23')
         / sum(epoch(dropoff_datetime - pickup_datetime)) FILTER (pickup_datetime >= '2020-03-23'), 1) AS "lockdown"
FROM trips
WHERE data_file_year = 2020 AND data_file_month = 3 AND trip_distance <= 50
  AND dropoff_datetime - pickup_datetime BETWEEN INTERVAL 1 MINUTE AND INTERVAL 2 HOURS
GROUP BY ALL
ORDER BY ALL;

/* md
A normal week has a rhythm, busiest at six in the evening. The white square on Sunday isn't a gap in the data: at two in the morning of March 8, clocks jumped to three.
*/
;

-- @week [Pickups by weekday and hour, March 2 to 8]
-- heatmap { x: "hour", y: "weekday", value: "trips" }
SELECT hour(pickup_datetime) AS hour, isodow(pickup_datetime) || ' ' || dayname(pickup_datetime) AS weekday,
       count(*) AS trips
FROM trips
WHERE data_file_year = 2020 AND data_file_month = 3
  AND pickup_datetime >= '2020-03-02' AND pickup_datetime < '2020-03-09'
GROUP BY ALL
ORDER BY weekday, hour;

-- @neighborhood_clock [When each neighborhood hails a cab, 10,000 sampled rides]
-- ridgeline { x: "hour", color: "place", xLabel: "Hour of the day" }
SELECT place, hour
FROM (
  SELECT CASE pickup_location_id WHEN '132' THEN 'JFK Airport' WHEN '186' THEN 'Penn Station'
              WHEN '230' THEN 'Times Square' WHEN '79' THEN 'East Village' WHEN '236' THEN 'Upper East Side' END AS place,
         hour(pickup_datetime) + minute(pickup_datetime) / 60 AS hour
  FROM trips
  WHERE data_file_year = 2020 AND data_file_month = 3 AND pickup_datetime < '2020-03-09'
    AND pickup_location_id IN ('132', '186', '230', '79', '236')
) USING SAMPLE reservoir(10000 ROWS) REPEATABLE (7);

/* md
## 4. Following the money

Count the rides at each fare and the curve falls smoothly, until **$52**, which is 40 times as common as $51 or $53. It isn't a data error. It was the flat fare between Manhattan and JFK Airport.
*/
;

-- @fares [Rides by fare, in whole dollars]
-- bar { x: "fare", y: "trips", color: "kind" }
SELECT fare_amount::int AS fare, if(fare = 52, 'JFK flat fare', 'Metered') AS kind, count(*) AS trips
FROM trips
WHERE data_file_year = 2020 AND data_file_month = 3 AND fare_amount BETWEEN 30 AND 75
GROUP BY ALL
ORDER BY ALL;

-- @bill [Who gets what of an average card payment]
-- waterfall { x: "part", y: "dollars", yFormat: "$.2f" }
UNPIVOT (
  SELECT round(avg(fare_amount), 2) AS "Fare", round(avg(extra), 2) AS "Surcharges",
         round(avg(mta_tax), 2) AS "Transit tax", round(avg(tip_amount), 2) AS "Tip",
         round(avg(tolls_amount), 2) AS "Tolls"
  FROM trips
  WHERE data_file_year = 2020 AND data_file_month = 3 AND payment_type = '1' AND total_amount BETWEEN 0 AND 1000
) ON COLUMNS(*) INTO NAME part VALUE dollars;

/* md
The next one goes back eleven years. It reads one small column of eight partitions, a few MB of 17.6 GB, for 62 million rides. Cash came back once, in the spring of 2020.
*/
;

-- @cash [How New York stopped paying cash, share of rides each June]
-- area { x: "june", y: "percent", color: "paid" }
SELECT make_date(data_file_year::int, 6, 1) AS june, if(payment_type = '1', 'Card', 'Cash') AS paid,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY june), 1) AS percent
FROM trips
WHERE data_file_month = 6 AND data_file_year IN (2011, 2013, 2016, 2018, 2019, 2020, 2021, 2022)
  AND payment_type IN ('1', '2')
GROUP BY ALL
ORDER BY ALL;

/* md
## 5. The blizzard nobody labeled

A control chart knows nothing about the weather. It marks the days that don't fit the month. On **February 1, 2021** a blizzard brought more than a foot of snow, and almost nine of ten rides didn't happen.
*/
;

-- @blizzard [Rides per day, February 2021, with limits at three standard deviations]
-- control { x: "day", y: "trips" }
SELECT pickup_datetime::date AS day, count(*) AS trips
FROM trips
WHERE data_file_year = 2021 AND data_file_month IN (1, 2)
  AND pickup_datetime >= '2021-02-01' AND pickup_datetime < '2021-03-01'
GROUP BY ALL
ORDER BY ALL;

/* md
## 6. A taxi to the moon

Real data is strange. One cab claims 269,804 miles in 16 minutes, more than the distance to the moon, for $19. Another ride cost a million dollars. `QUALIFY` keeps the top three of each kind.
*/
;

-- @records [Records that never happened]
WITH claims AS (
  SELECT pickup_datetime, dropoff_datetime,
         UNNEST([{'record': 'Longest ride, miles', 'value': trip_distance},
                 {'record': 'Highest total, $', 'value': total_amount}], recursive := true)
  FROM trips
  WHERE data_file_year = 2020 AND data_file_month = 3 AND (trip_distance > 1000 OR total_amount > 1000)
)
SELECT record, value, pickup_datetime, dropoff_datetime
FROM claims
QUALIFY row_number() OVER (PARTITION BY record ORDER BY value DESC) <= 3
ORDER BY record, value DESC;

-- @future [Rides dated in the future, counted from metadata]
SELECT data_file_year::varchar AS year, count(*) AS trips
FROM trips
WHERE data_file_year > 2026
GROUP BY ALL
ORDER BY ALL;

/* md
## 7. The same spring in Madrid

Another continent, another catalog: `ATTACH` adds the Iceberg REST catalog of Madrid's open data, 531 tables. One `JOIN` puts the city's bus riders beside New York's taxis, with February 2020 as 100. Madrid's buses came back to 88. New York's yellow cabs stayed near half.
*/
;

-- @attach [Madrid's catalog]
ATTACH IF NOT EXISTS '' AS madrid (TYPE iceberg, ENDPOINT 'https://storage.googleapis.com/carto-portolan-madrid/madrid-opendata',
  AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none');

-- @two_cities [Riders per month, February 2020 = 100]
-- line { x: "month", y: ["Madrid buses", "New York taxis"] }
WITH riders AS (
  SELECT date_trunc('month', strptime("Fecha", '%d/%m/%Y'))::date AS month, sum("TotalViajeros"::bigint) AS n
  FROM madrid.tab.emt_demanda_diaria_de_viajeros_de_autobus
  GROUP BY ALL
), taxis AS (
  SELECT make_date(data_file_year::int, data_file_month::int, 1) AS month, count(*) AS n
  FROM trips
  WHERE data_file_year BETWEEN 2019 AND 2022 AND (data_file_year, data_file_month) <> (2022, 12)
  GROUP BY ALL
)
SELECT month,
       round(100.0 * riders.n / first(riders.n) FILTER (month = '2020-02-01') OVER (), 1) AS "Madrid buses",
       round(100.0 * taxis.n / first(taxis.n) FILTER (month = '2020-02-01') OVER (), 1) AS "New York taxis"
FROM riders JOIN taxis USING (month)
ORDER BY month;

/* md
A calendar shows weekends, Easter and August at a glance, and one hole: storm Filomena. January 9, 2021 is missing from the data, and on January 10 the buses of Madrid carried **26 people**.
*/
;

-- @madrid_2021 [Bus riders in Madrid, every day of 2021]
-- calendar-heatmap { x: "day", y: "riders", weekStart: "monday" }
SELECT strptime("Fecha", '%d/%m/%Y')::date AS day, sum("TotalViajeros"::bigint) AS riders
FROM madrid.tab.emt_demanda_diaria_de_viajeros_de_autobus
WHERE "Fecha" LIKE '%/2021'
GROUP BY ALL
ORDER BY ALL;

/* md
## 8. Time travel

An Iceberg table keeps its snapshots. This one was loaded in 109 commits on January 7, 2026, and each of them can still be queried as if it were the latest.
*/
;

-- @time_travel [The same count at three moments]
-- bar { x: "moment", y: "trips", sort: "none", labels: "trips" }
SELECT '21:37' AS moment, count(*) AS trips
FROM iceberg_scan('gs://biglake-public-nyc-taxi-iceberg/public_data/nyc_taxicab/metadata/00109-695d5e87-0000-29a8-bac6-582429cb4dac.metadata.json',
  snapshot_from_timestamp := '2026-01-07 21:37:00')
UNION ALL
SELECT '22:00', count(*)
FROM iceberg_scan('gs://biglake-public-nyc-taxi-iceberg/public_data/nyc_taxicab/metadata/00109-695d5e87-0000-29a8-bac6-582429cb4dac.metadata.json',
  snapshot_from_timestamp := '2026-01-07 22:00:00')
UNION ALL
SELECT 'now', count(*)
FROM trips;

/* md
## 9. Under the hood

`EXPLAIN ANALYZE` shows what the engine did: files skipped, row groups and pages read, bytes, requests, and how long it waited for the network. Step times show as zero: the module has no clock for them yet.
*/
;

-- @plan [What the busiest day of April 2020 costs]
EXPLAIN ANALYZE
SELECT pickup_datetime::date AS day, count(*) AS trips
FROM trips
WHERE data_file_year = 2020 AND data_file_month = 4
GROUP BY ALL
ORDER BY trips DESC
LIMIT 1;

/* md
And the rows themselves: every ride of April 2020. Scroll as far as you like, or click a column to sort. The result stays in the engine, and the table fetches what it shows.
*/
;

-- @april_2020 [Every ride of April 2020]
SELECT pickup_datetime, dropoff_datetime, passenger_count, trip_distance, fare_amount, tip_amount, total_amount
FROM trips
WHERE data_file_year = 2020 AND data_file_month = 4
ORDER BY pickup_datetime;

/* md
Data: [NYC Taxi and Limousine Commission](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page), published as an Iceberg table by Google. Amounts and distances are rounded to whole numbers there. Bus riders: Ayuntamiento de Madrid, as an Iceberg catalog by CARTO.
*/
;
