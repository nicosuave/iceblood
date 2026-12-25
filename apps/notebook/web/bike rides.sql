/* md
# A year of bike rides

This notebook runs in your browser: the window and iceblood are two WebAssembly modules, and no query leaves this tab. The rides are made up.

Change a query and press Ctrl or Cmd with Enter. Tables are under *Attached*.
*/
;

-- @by_week [Rides by week]
-- area { x: "week", y: "rides", color: "rider" }
SELECT date_trunc('week', started)::date AS week, rider, count(*) AS rides
FROM rides
GROUP BY ALL
ORDER BY ALL;

-- @by_hour [When people ride on weekdays]
-- line { x: "hour", y: "rides", color: "rider" }
SELECT hour(started) AS hour, rider, count(*) AS rides
FROM rides
WHERE isodow(started) <= 5
GROUP BY ALL
ORDER BY ALL;

-- @busiest [Busiest station of each district]
SELECT s.district, s.name AS station, s.docks, count(*) AS rides, round(avg(r.minutes), 1) AS minutes, sum(r.paid) AS paid
FROM rides r
JOIN stations s ON s.id = r.from_id
GROUP BY ALL
QUALIFY row_number() OVER (PARTITION BY s.district ORDER BY count(*) DESC) = 1
ORDER BY rides DESC;

-- @all_rides [Every ride]
SELECT r.id, r.started, a.name AS start, b.name AS destination, r.minutes, r.km, r.rider, r.paid
FROM rides r
JOIN stations a ON a.id = r.from_id
JOIN stations b ON b.id = r.to_id
ORDER BY r.started;
