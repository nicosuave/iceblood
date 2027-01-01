/* md
# 53 million bike rides

Every time somebody unlocks a Citi Bike in New York, a row appears in this table: when, from where, to where, on which bike. That makes **53 million rides** from July 2013 to May 2018, read live from Google's public Iceberg table.

This one is heavy, so nothing runs until you ask: the first two cells download about **860 MB**, the whole notebook nearly 5 GB. Press **Run all** at the top, or run one cell with its button or *Ctrl* or *Cmd* and *Enter*.
*/
;

-- @totals [Five years in four numbers]
-- metric { y: ["rides", "bikes", "stations", "years in the saddle"] }
SELECT count(*) AS rides, count(DISTINCT bikeid) AS bikes,
       count(DISTINCT start_station_name) AS stations,
       round(sum(tripduration) FILTER (tripduration < 86400) / 86400 / 365.25)
         AS "years in the saddle"
FROM google.new_york_citibike.citibike_trips
WHERE starttime IS NOT NULL;

-- @by_month [Rides per month]
-- area { x: "month", y: "rides", color: "rider" }
SELECT date_trunc('month', starttime)::date AS month, usertype AS rider, count(*) AS rides
FROM google.new_york_citibike.citibike_trips
WHERE starttime IS NOT NULL
GROUP BY ALL
ORDER BY ALL;

/* md
Winters bite, summers grow. The straight line across the winter of 2016 is not a mild one: October 2016 to March 2017 are **missing from the table**, which instead holds 5.8 million rows with nothing in them. That is what `starttime IS NOT NULL` leaves out.

## 1. The week has two shapes

Count rides by weekday and hour and the city shows its working day: two dark columns at eight in the morning and at five and six in the evening. On Saturday and Sunday they melt into one long afternoon.
*/
;

-- @week [Rides by weekday and hour, May 2018]
-- heatmap { x: "hour", y: "weekday", value: "rides" }
SELECT hour(starttime) AS hour, isodow(starttime) || ' ' || dayname(starttime) AS weekday,
       count(*) AS rides
FROM google.new_york_citibike.citibike_trips
WHERE starttime >= '2018-05-01'
GROUP BY ALL
ORDER BY weekday, hour;

/* md
Now split the riders. **Subscribers** pay by the year and ride to work. **Customers** buy a day pass and ride for the view. The same bikes, on two different clocks.
*/
;

-- @clocks [When each kind of rider rides, share of their rides in %]
-- line { x: "hour", y: "percent", color: "rider", xLabel: "Hour of the day" }
SELECT hour(starttime) AS hour, usertype AS rider,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY usertype), 2) AS percent
FROM google.new_york_citibike.citibike_trips
WHERE starttime >= '2018-05-01'
GROUP BY ALL
ORDER BY ALL;

/* md
## 2. The tide

Every weekday morning bikes drain from Penn Station, the bus terminal on 42nd Street and the East Village, and pile up among the offices of Midtown and the Flatiron. In the evening they flow back. For each station, count the bikes that arrive minus those that leave, on weekday mornings and evenings.
*/
;

-- @tide [Bikes gained or lost by a station, weekdays in May 2018]
-- bar { x: "station", y: ["morning, 6 to 11", "evening, 16 to 21"], sort: "none", stacked: false }
WITH moves AS (
  SELECT start_station_name AS station, hour(starttime) AS hour, -1 AS bikes
  FROM google.new_york_citibike.citibike_trips
  WHERE starttime >= '2018-05-01' AND isodow(starttime) < 6
  UNION ALL
  SELECT end_station_name, hour(stoptime), 1
  FROM google.new_york_citibike.citibike_trips
  WHERE starttime >= '2018-05-01' AND isodow(starttime) < 6
), net AS (
  SELECT station, sum(bikes) FILTER (hour BETWEEN 6 AND 10) AS morning,
         sum(bikes) FILTER (hour BETWEEN 16 AND 20) AS evening
  FROM moves
  GROUP BY ALL
)
SELECT station, morning AS "morning, 6 to 11", evening AS "evening, 16 to 21"
FROM net
QUALIFY row_number() OVER (ORDER BY morning) <= 5
  OR row_number() OVER (ORDER BY morning DESC) <= 5
ORDER BY morning;

/* md
Somebody has to push the tide back. A bike that starts its next ride at a different station than where its last one ended **didn't ride there: most likely, a van took it**. `lag` finds those jumps, by the hour in which the bike reappears.
*/
;

-- @vans [Bikes that moved without a rider, May 2018]
-- radial { x: "hour", y: "bikes moved" }
WITH hops AS (
  SELECT starttime, start_station_id AS here,
         lag(end_station_id) OVER (PARTITION BY bikeid ORDER BY starttime) AS before
  FROM google.new_york_citibike.citibike_trips
  WHERE starttime >= '2018-05-01'
)
SELECT hour(starttime) AS hour, count(*) AS "bikes moved"
FROM hops
WHERE here <> before
GROUP BY ALL
ORDER BY ALL;

/* md
## 3. Racing the meter

A day pass covers 30 minutes per ride, a subscription 45. After that the meter runs. You can see people watching the clock: the customers' curve starts to fall well before the half hour, and the subscribers' has a small cliff at 45.
*/
;

-- @meter [How long rides last, May 2018]
-- line { x: "minutes", y: "percent", color: "rider", references: [{ axis: "x", value: 30, label: "30 min" }, { axis: "x", value: 45, label: "45 min" }] }
SELECT tripduration // 60 AS minutes, usertype AS rider,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY usertype), 3) AS percent
FROM google.new_york_citibike.citibike_trips
WHERE starttime >= '2018-05-01' AND tripduration < 70 * 60
GROUP BY ALL
ORDER BY ALL;

/* md
## 4. The mystery of the 49-year-olds

Riders give their year of birth. Subscribers peak around thirty, as you would expect. Customers, it seems, are almost all **exactly 49 years old**.
*/
;

-- @ages [Rides by age of the rider, May 2018]
-- bar { x: "age", y: "rides", color: "rider" }
SELECT 2018 - birth_year AS age, usertype AS rider, count(*) AS rides
FROM google.new_york_citibike.citibike_trips
WHERE starttime >= '2018-05-01' AND birth_year BETWEEN 1938 AND 2002
GROUP BY ALL
ORDER BY ALL;

/* md
It looks like a default: 1969 is what is on record when nobody fills in the form. One suspicious bar tells you more about the sign-up screen than about the riders.

For subscribers the ages look real, and so does what they do to your legs. This is the distance between the stations as the crow flies over the time the ride took, so the true speeds are higher, but the slope is the point.
*/
;

-- @speed [Average speed of subscribers by age, miles per hour as the crow flies]
-- scatter { x: "age", y: "mph", color: "gender" }
SELECT 2018 - birth_year AS age, gender,
       round(3600 * sum(7918 * asin(sqrt(
         pow(sin(radians(end_station_latitude - start_station_latitude) / 2), 2)
         + cos(radians(start_station_latitude)) * cos(radians(end_station_latitude))
         * pow(sin(radians(end_station_longitude - start_station_longitude) / 2), 2))))
         / sum(tripduration), 2) AS mph
FROM google.new_york_citibike.citibike_trips
WHERE starttime >= '2018-05-01' AND usertype = 'Subscriber' AND gender <> 'unknown'
  AND start_station_id <> end_station_id AND tripduration < 7200
  AND birth_year BETWEEN 1948 AND 2000
GROUP BY ALL
ORDER BY ALL;

/* md
## 5. Snow days

A control chart knows nothing about the weather. It marks the days that don't fit their month. In January 2018 it finds the **blizzard of January 4**: 1,922 rides, after 24,000 the day before.
*/
;

-- @snow [Rides per day, January 2018, with limits at three standard deviations]
-- control { x: "day", y: "rides" }
SELECT starttime::date AS day, count(*) AS rides
FROM google.new_york_citibike.citibike_trips
WHERE starttime >= '2018-01-01' AND starttime < '2018-02-01'
GROUP BY ALL
ORDER BY ALL;

/* md
## 6. The life of bike 18104

One bike was ridden more than any other: **7,222 times** in five years, 1,766 hours in all, from 601 different stations. Here are its rides per month, and its five busiest days.
*/
;

-- @bike [Rides of bike 18104 per month]
-- bar { x: "month", y: "rides" }
SELECT date_trunc('month', starttime)::date AS month, count(*) AS rides
FROM google.new_york_citibike.citibike_trips
WHERE bikeid = 18104 AND starttime IS NOT NULL
GROUP BY ALL
ORDER BY ALL;

-- @busy_days [Its busiest days]
SELECT starttime::date AS day, count(*) AS rides,
       round(sum(tripduration) / 3600.0, 1) AS hours,
       first(start_station_name ORDER BY starttime) AS "woke up at",
       last(end_station_name ORDER BY starttime) AS "slept at"
FROM google.new_york_citibike.citibike_trips
WHERE bikeid = 18104 AND starttime IS NOT NULL
GROUP BY ALL
ORDER BY rides DESC, day
LIMIT 5;

/* md
**Try next:** pick your own bike number in the last two cells, or swap `2018-05-01` for a winter month in the heatmap.

Data: [Citi Bike system data](https://citibikenyc.com/system-data), published as an Iceberg table by Google.
*/
;
