/* md
# Austin on two wheels

Every time somebody pulls a MetroBike from a dock in Austin, a row lands in this table: when, where it started, where it ended, and which bike rolled out. That makes **2.27 million trips** from December 2013 to June 2024, read live from Google's public Iceberg table.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @totals [Ten and a half years in four numbers]
-- metric { y: ["trips", "bikes", "stations", "years in the saddle"] }
SELECT count(*) AS trips,
       count(DISTINCT bike_id) AS bikes,
       count(DISTINCT start_station_id) AS stations,
       round(sum(duration_minutes) FILTER (duration_minutes < 1440) / 525960.0, 1)
         AS "years in the saddle"
FROM google.austin_bikeshare.bikeshare_trips;

-- @electric_takeover [Trips per month by bike type, December 2013 to June 2024]
-- area { x: "month", y: "trips", color: "bike" }
SELECT date_trunc('month', start_time)::date AS month,
       bike_type AS bike,
       count(*) AS trips
FROM google.austin_bikeshare.bikeshare_trips
GROUP BY ALL
ORDER BY ALL;

/* md
The timeline holds three chapters in one shape. A wave in spring 2018 pushed monthly trips above 70,000, followed by a steep drop in 2019. Then **electric bikes took over almost the whole fleet within three years**, rising from 3% of trips in 2019 to 65% in 2020, 92% in 2023 and 94% in early 2024. The table stops on June 30, 2024.

## 1. The timezone trap

In the schema, `start_time` is `TIMESTAMP WITH TIME ZONE` with `+00` at the end. Shifting it to Austin's Central Time would slide the whole day off by five or six hours. Count rides by the raw hour instead: **the city bottoms out at 4 AM and peaks at 5 PM**. The timestamps are already Austin local time, just stamped `+00`, so every clock query here reads `hour(start_time)` directly.
*/
;

-- @week_rhythm [Trips by weekday and hour of local time, 2022 to 2023]
-- heatmap { x: "hour", y: "weekday", value: "trips" }
SELECT hour(start_time) AS hour,
       isodow(start_time) || ' ' || dayname(start_time) AS weekday,
       count(*) AS trips
FROM google.austin_bikeshare.bikeshare_trips
WHERE start_time >= '2022-01-01' AND start_time < '2024-01-01'
GROUP BY ALL
ORDER BY weekday, hour;

/* md
Weekdays climb from 7 AM through a midday campus rush to a peak at 5 and 6 PM, then taper off past midnight. Weekends start slower and stretch into one broad afternoon block.

## 2. Festival fever and an ice storm

A calendar of every day in 2016 picks out Austin's two biggest events without a single label. **South by Southwest in March and both weekends of Austin City Limits in October** jump to four and five times an ordinary day, peaking at 2,151 trips on Thursday, March 17 and 2,076 on Saturday, October 8.
*/
;

-- @calendar_2016 [Trips per day in 2016, showing SXSW in March and ACL in October]
-- calendar-heatmap { x: "day", y: "trips", weekStart: "monday" }
SELECT start_time::date AS day, count(*) AS trips
FROM google.austin_bikeshare.bikeshare_trips
WHERE start_time >= '2016-01-01' AND start_time < '2017-01-01'
GROUP BY ALL
ORDER BY ALL;

/* md
Weather cuts the other way. A control chart of early 2023 catches the **February 2023 Austin ice storm**: rides fell from 463 on January 28 to 14 on January 31, and **February 1 recorded zero trips**, the only completely empty day in the table after its opening week in December 2013.
*/
;

-- @ice_storm [Trips per day, January 15 to February 20, 2023, with three-sigma limits]
-- control { x: "day", y: "trips" }
WITH days AS (
  SELECT d::date AS day
  FROM generate_series(DATE '2023-01-15', DATE '2023-02-20', INTERVAL 1 DAY) AS t(d)
), counts AS (
  SELECT start_time::date AS day, count(*) AS trips
  FROM google.austin_bikeshare.bikeshare_trips
  WHERE start_time >= '2023-01-15' AND start_time < '2023-02-21'
  GROUP BY ALL
)
SELECT days.day, coalesce(counts.trips, 0) AS trips
FROM days LEFT JOIN counts USING (day)
ORDER BY days.day;

/* md
## 3. How UT Austin remade the network

There are 60 distinct `subscriber_type` labels in the table, full of promotions, trailing spaces and renames. Collapsing them into five plans shows what drove 2018: **UT Austin student memberships arrived and added 242,392 trips in a single year**, then fell sharply in 2019 and 2020 before climbing back to lead the system again in 2022 and 2023.
*/
;

-- @who_pays [Trips per year by pass type, 2014 to 2023]
-- bar { x: "year", y: "trips", color: "plan", sort: "none" }
SELECT year(start_time)::varchar AS year,
       CASE
         WHEN subscriber_type ILIKE '%student%' THEN 'Student'
         WHEN regexp_matches(subscriber_type, '(?i)local365|annual|founding') THEN 'Annual'
         WHEN regexp_matches(subscriber_type, '(?i)local30|local31') THEN 'Monthly'
         WHEN regexp_matches(subscriber_type, '(?i)pay-as-you-ride|single') THEN 'Pay-per-ride'
         ELSE 'Visitor pass'
       END AS plan,
       count(*) AS trips
FROM google.austin_bikeshare.bikeshare_trips
WHERE start_time >= '2014-01-01' AND start_time < '2024-01-01'
GROUP BY ALL
ORDER BY year, plan;

/* md
How riders pay tells you how long they ride. Among rides up to 90 minutes, **students take short campus hops with a median of 6 minutes**, and annual members sit close behind at 8 minutes. Pay-per-ride and visitor-pass riders stay out three times as long, with medians of 23 and 22 minutes and upper quartiles near 40.
*/
;

-- @durations [Trip length in minutes by pass type, 5,000 sampled rides under 90 min]
-- box { x: "plan", y: "minutes", showOutliers: false }
SELECT plan, minutes
FROM (
  SELECT duration_minutes AS minutes,
         CASE
           WHEN subscriber_type ILIKE '%student%' THEN 'Student'
           WHEN regexp_matches(subscriber_type, '(?i)local365|annual|founding') THEN 'Annual'
           WHEN regexp_matches(subscriber_type, '(?i)local30|local31') THEN 'Monthly'
           WHEN regexp_matches(subscriber_type, '(?i)pay-as-you-ride|single')
             THEN 'Pay-per-ride'
           ELSE 'Visitor pass'
         END AS plan
  FROM google.austin_bikeshare.bikeshare_trips
  WHERE duration_minutes BETWEEN 2 AND 90
) USING SAMPLE reservoir(5000 ROWS) REPEATABLE (7);

/* md
## 4. Four broken months and two different cities

Before comparing one-way and round trips, inspect `end_station_id`. First, the column is text instead of an integer because **119 trips at ACL 2019 logged `'Event'` as their end station**. Second, four months have broken destinations: **all 26,547 trips in November 2022 have a null end station**, and **every trip in February, May and July 2023 copies the start station as the end station**, which would create a fake 100% round-trip rate if left in.
*/
;

-- @data_quirks [Months with missing or copied end stations, plus non-numeric IDs]
SELECT strftime(date_trunc('month', start_time), '%Y-%m') AS period,
       CASE
         WHEN end_station_id = 'Event' THEN 'Non-numeric ID (Event)'
         WHEN count(*) FILTER (end_station_id IS NULL) = count(*) THEN 'All end IDs null'
         ELSE 'All end IDs equal start ID'
       END AS issue,
       count(*) AS trips
FROM google.austin_bikeshare.bikeshare_trips
WHERE end_station_id = 'Event'
   OR date_trunc('month', start_time)::date
      IN ('2022-11-01', '2023-02-01', '2023-05-01', '2023-07-01')
GROUP BY date_trunc('month', start_time), end_station_id = 'Event'
ORDER BY period, issue;

/* md
Filter out those four months and normalize punctuation in station names (many docks switched from `&` to `/`, and some IDs were later moved to new corners), and **Austin splits cleanly into two bike networks**. UT campus stations crowd the bottom left with 5-to-8-minute one-way hops and under 10% round trips. Parks along Lady Bird Lake sit in the top right: Zilker Park and Riverside/South Lamar run near 30% round trips with medians of 25 to 29 minutes.
*/
;

-- @station_split [Top 25 stations: round-trip share vs median trip length, clean months]
-- scatter { x: "round trips, %", y: "median minutes", color: "area", label: "station" }
WITH clean AS (
  SELECT regexp_replace(
           regexp_replace(
             regexp_replace(
               regexp_replace(trim(start_station_name), '\s*&\s*', '/'),
               ' @ S\. Lamar$', '/South Lamar'
             ),
             ' St @ Cummings$', '/Cummings'
           ),
           ' @.*$', ''
         ) AS station,
         duration_minutes AS mins,
         start_station_id::varchar = end_station_id AS is_round
  FROM google.austin_bikeshare.bikeshare_trips
  WHERE start_station_name IS NOT NULL AND end_station_id IS NOT NULL
    AND date_trunc('month', start_time)::date
        NOT IN ('2022-11-01', '2023-02-01', '2023-05-01', '2023-07-01')
), by_station AS (
  SELECT station,
         count(*) AS trips,
         round(100.0 * count(*) FILTER (is_round) / count(*), 1) AS "round trips, %",
         round(median(mins), 1) AS "median minutes"
  FROM clean
  GROUP BY station
  ORDER BY trips DESC
  LIMIT 25
)
SELECT station,
       CASE
         WHEN regexp_matches(station, '(?i)speedway|keeton|21st|22nd|23rd|26th|28th')
           OR regexp_matches(station, '(?i)guadalupe|nueces|rio grande') THEN 'UT campus'
         WHEN regexp_matches(station, '(?i)zilker|barton|riverside|rainey|muraida')
           THEN 'Parks & lake'
         ELSE 'Downtown'
       END AS area,
       "round trips, %",
       "median minutes"
FROM by_station;

/* md
## 5. Ten-year veterans and electric workhorses

A handful of original pedal bikes stayed on the street for more than a decade. **Bike 425 worked for 3,834 days** from December 21, 2013 to June 20, 2024, and bike 661 rolled out on opening day (December 12, 2013). Yet the electric bikes that arrived in February 2020 out-rode them in less than half the time: **bike 18947 leads the entire fleet with 3,994 trips** in just over four years.
*/
;

-- @bike_careers [Service spans: 6 longest-running classics vs 6 busiest electrics]
-- range { x: "first ride", xEnd: "last ride", y: "bike", label: "trips" }
WITH stats AS (
  SELECT bike_id,
         bike_type,
         count(*) AS trips,
         min(start_time)::date AS "first ride",
         max(start_time)::date AS "last ride",
         datediff('day', min(start_time)::date, max(start_time)::date) AS span
  FROM google.austin_bikeshare.bikeshare_trips
  WHERE bike_id IS NOT NULL
  GROUP BY ALL
)
SELECT bike_type || ' #' || bike_id AS bike,
       "first ride",
       "last ride",
       trips::varchar || ' trips' AS trips
FROM stats
QUALIFY (bike_type = 'classic' AND row_number() OVER (
          PARTITION BY bike_type ORDER BY span DESC, trips DESC) <= 6)
     OR (bike_type = 'electric' AND row_number() OVER (
          PARTITION BY bike_type ORDER BY trips DESC) <= 6)
ORDER BY bike_type, "first ride";

/* md
## 6. Inspect a station

Pick a station below to see its hourly clock and top destinations. Compare `21st/Speedway @ PCL` (a campus hub with 3-to-8-minute rides to nearby dorm docks) against `Zilker Park` (an afternoon loop around the park).
*/
;

/* input
name: station
label: Station
type: dropdown
options: [21st/Speedway @ PCL, Zilker Park, Dean Keeton/Speedway, Barton Springs Pool, Rainey/Cummings, Riverside/South Lamar, 2nd/Congress, Plaza Saltillo]
default: 21st/Speedway @ PCL
*/
;

-- @station_clock [Departures by hour of local time from the selected station]
-- radial { x: "hour", y: "trips" }
WITH picked(label, id) AS (
  VALUES ('21st/Speedway @ PCL', 3798),
         ('Zilker Park', 2574),
         ('Dean Keeton/Speedway', 2498),
         ('Barton Springs Pool', 2572),
         ('Rainey/Cummings', 2707),
         ('Riverside/South Lamar', 2575),
         ('2nd/Congress', 2494),
         ('Plaza Saltillo', 2542)
)
SELECT hour(t.start_time) AS hour, count(*) AS trips
FROM google.austin_bikeshare.bikeshare_trips AS t
JOIN picked ON t.start_station_id = picked.id
WHERE picked.label = {{station}}
GROUP BY ALL
ORDER BY hour;

-- @station_dests [Top 10 destinations from the selected station, excluding broken months]
WITH picked(label, id) AS (
  VALUES ('21st/Speedway @ PCL', 3798),
         ('Zilker Park', 2574),
         ('Dean Keeton/Speedway', 2498),
         ('Barton Springs Pool', 2572),
         ('Rainey/Cummings', 2707),
         ('Riverside/South Lamar', 2575),
         ('2nd/Congress', 2494),
         ('Plaza Saltillo', 2542)
)
SELECT regexp_replace(
         regexp_replace(trim(t.end_station_name), '\s*&\s*', '/'),
         '@([^ ])', '@ \1'
       ) AS destination,
       count(*) AS trips,
       round(median(t.duration_minutes), 1) AS "median min",
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS "share %"
FROM google.austin_bikeshare.bikeshare_trips AS t
JOIN picked ON t.start_station_id = picked.id
WHERE picked.label = {{station}}
  AND t.end_station_id IS NOT NULL
  AND t.end_station_name IS NOT NULL
  AND date_trunc('month', t.start_time)::date
      NOT IN ('2022-11-01', '2023-02-01', '2023-05-01', '2023-07-01')
GROUP BY destination
ORDER BY trips DESC
LIMIT 10;

/* md
**Try next:** switch the station dropdown above to `Zilker Park` or `Rainey/Cummings`, or change `2016` in the calendar heatmap to `2020` to watch SXSW and ACL disappear.

Data: [City of Austin MetroBike Trips](https://data.austintexas.gov/Transportation-and-Mobility/Austin-MetroBike-Trips/tyfh-5r8s), published as an Iceberg table by Google.
*/
;
