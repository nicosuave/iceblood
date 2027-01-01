/* md
# New York taxis in 2022

New York runs two street-hail taxi fleets under one city regulator: the iconic yellow cabs and the green Boro Taxis. Together they logged **37 million rides** in the first eleven months of 2022, matched here to all 263 city taxi zones.

Run a cell with *Ctrl* or *Cmd* and *Enter*, edit any query, or switch to **App** at the top to explore the charts without the SQL.
*/
;

-- @totals [January to November 2022 in four numbers]
-- metric { y: ["yellow rides", "green rides", "zones served", "card share %"] }
WITH y AS (
  SELECT count(*) AS yellow_rides,
         count(*) FILTER (payment_type = '1') AS card_rides
  FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
), g AS (
  SELECT count(*) AS green_rides
  FROM google.new_york_taxi_trips.tlc_green_trips_2022
)
SELECT y.yellow_rides AS "yellow rides",
       g.green_rides AS "green rides",
       z.zones AS "zones served",
       round(100.0 * y.card_rides / y.yellow_rides, 1) AS "card share %"
FROM y CROSS JOIN g
CROSS JOIN (
  SELECT count(*) AS zones FROM google.new_york_taxi_trips.taxi_zone_geom
) z;

-- @by_month [Taxi rides per month, January to November 2022]
-- area { x: "month", y: "rides", color: "fleet" }
SELECT make_date(data_file_year::int, data_file_month::int, 1) AS month,
       'Yellow' AS fleet, count(*) AS rides
FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
GROUP BY ALL
UNION ALL
SELECT make_date(data_file_year::int, data_file_month::int, 1) AS month,
       'Green' AS fleet, count(*) AS rides
FROM google.new_york_taxi_trips.tlc_green_trips_2022
GROUP BY ALL
ORDER BY month, fleet;

/* md
Both tables stop at November: **December 2022 is missing** from both yellow and green data. Yellow rides start low in January at 2.46 million, climb above 3.5 million in spring, dip over summer, and peak at **3.68 million in October**.

## 1. Yellow owns Midtown, green lives above 96th Street

By law, green cabs cannot pick up street hails in Manhattan south of East 96th Street and West 110th Street, or at the two city airports. Split Manhattan along that line and the map splits in two: **yellow takes 87.8% of its matched city rides in Midtown and Lower Manhattan**, while **green does 53.7% of its business in Upper Manhattan** (East Harlem, Central Harlem, Morningside Heights, and Washington Heights) and almost all the rest in Queens, Brooklyn, and the Bronx.
*/
;

-- @boroughs [Share of pickups by area in %, October 2022]
-- bar { x: "area", y: ["Yellow %", "Green %"], sort: "none", stacked: false }
WITH zones AS (
  SELECT zone_id,
         CASE
           WHEN zone_id IN ('132', '138') THEN 'JFK & LaGuardia'
           WHEN zone_id IN ('41', '42', '74', '75', '116', '120', '127', '128',
                            '152', '153', '166', '194', '202', '243', '244')
             THEN 'Upper Manhattan'
           WHEN borough = 'Manhattan' THEN 'Manhattan, south'
           ELSE borough
         END AS area
  FROM google.new_york_taxi_trips.taxi_zone_geom
), y AS (
  SELECT coalesce(z.area, 'Other') AS area, count(*) AS rides
  FROM google.new_york_taxi_trips.tlc_yellow_trips_2022 t
  LEFT JOIN zones z ON t.pickup_location_id = z.zone_id
  WHERE t.data_file_month = 10
  GROUP BY ALL
), g AS (
  SELECT coalesce(z.area, 'Other') AS area, count(*) AS rides
  FROM google.new_york_taxi_trips.tlc_green_trips_2022 t
  LEFT JOIN zones z ON t.pickup_location_id = z.zone_id
  WHERE t.data_file_month = 10
  GROUP BY ALL
)
SELECT area,
       round(100.0 * coalesce(y.rides, 0) / sum(coalesce(y.rides, 0)) OVER (), 1)
         AS "Yellow %",
       round(100.0 * coalesce(g.rides, 0) / sum(coalesce(g.rides, 0)) OVER (), 1)
         AS "Green %"
FROM y FULL OUTER JOIN g USING (area)
WHERE area IN ('Manhattan, south', 'Upper Manhattan', 'JFK & LaGuardia',
               'Queens', 'Brooklyn', 'Bronx')
ORDER BY "Yellow %" DESC;

/* md
In East Harlem North, green cabs actually outnumber yellow cabs, 13,275 pickups to 8,978. Across the whole dataset, about 1.4% of yellow pickups carry zone IDs 264 or 265 (unknown or outside the city) and do not match the 263 rows in the zone table.

## 2. The busiest rides in town

Join every yellow trip of 2022 to its pickup and dropoff zone and the top of the table is remarkably short-distance. **The four busiest routes in New York never leave the Upper East Side**, with average meter fares between $5.75 and $7.28.
*/
;

-- @top_pairs [Top 12 yellow taxi zone pairs, Jan to Nov 2022]
WITH pairs AS (
  SELECT pickup_location_id, dropoff_location_id, count(*) AS rides,
         round(avg(fare_amount) FILTER (fare_amount BETWEEN 0 AND 500), 2)
           AS "avg fare $"
  FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
  WHERE pickup_location_id NOT IN ('264', '265')
    AND dropoff_location_id NOT IN ('264', '265')
  GROUP BY ALL
  ORDER BY rides DESC
  LIMIT 12
)
SELECT pz.zone_name AS pickup, dz.zone_name AS dropoff,
       p.rides, p."avg fare $"
FROM pairs p
JOIN google.new_york_taxi_trips.taxi_zone_geom pz ON p.pickup_location_id = pz.zone_id
JOIN google.new_york_taxi_trips.taxi_zone_geom dz ON p.dropoff_location_id = dz.zone_id
ORDER BY p.rides DESC;

/* md
Row seven is a surprise: **91,391 rides start and end at JFK Airport**, with an average fare of $30.96. Half of them cover 0.02 miles or less. Almost 24,000 are negotiated-fare trips (`rate_code = '5.0'`) that charge $63 on average for about half a mile on the meter.

## 3. The $52 wall and the three airports

Plot yellow cab rides by whole-dollar fare between $20 and $85 and the smooth curve hits a wall at **$52**: **156,459 rides in October**, more than sixty times as many as $51 or $53. That was the city's flat fare between JFK Airport and Manhattan throughout January to November 2022, before the December fare hike.
*/
;

-- @flat_fare [Yellow rides by whole-dollar fare, $20 to $85, October 2022]
-- bar { x: "fare", y: "rides", color: "kind", xLabel: "Meter fare ($)" }
SELECT fare_amount::int AS fare,
       if(fare_amount::int = 52, 'JFK flat fare ($52)', 'Metered') AS kind,
       count(*) AS rides
FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
WHERE data_file_month = 10 AND fare_amount BETWEEN 20 AND 85
GROUP BY ALL
ORDER BY fare;

/* md
Compare all three New York area airports side by side. **JFK** bunches tightly at its $52 flat fare, **LaGuardia** runs on the meter with a median near $32, and **Newark** stretches far higher: it is the longest ride of the three, and it crosses a state line.
*/
;

-- @airports [Meter fare distribution by airport, 6,000 sampled yellow rides, October 2022]
-- violin { x: "airport", y: "fare", yLabel: "Meter fare ($)" }
SELECT airport, fare
FROM (
  SELECT CASE
           WHEN pickup_location_id = '132' OR dropoff_location_id = '132' THEN 'JFK'
           WHEN pickup_location_id = '138' OR dropoff_location_id = '138' THEN 'LaGuardia'
           ELSE 'Newark'
         END AS airport,
         fare_amount::double AS fare
  FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
  WHERE data_file_month = 10
    AND (pickup_location_id IN ('1', '132', '138')
         OR dropoff_location_id IN ('1', '132', '138'))
    AND fare_amount BETWEEN 10 AND 110
) USING SAMPLE reservoir(6000 ROWS) REPEATABLE (7);

/* md
## 4. The preset button trap

Cash tips are almost never entered into the meter, so card rides are where tipping shows up. Divide card tips by `fare_amount` and you see a blurry hill around 25% to 30%. Divide them instead by **`total_amount - tip_amount - airport_fee`** and three razor-sharp needles appear at **20%, 25%, and 30%**.
*/
;

-- @tip_buttons [Card tip % by base amount, share of tipped yellow rides in %, Oct 2022]
-- line { x: "pct", y: "share", color: "base", xLabel: "Tip %", references: [{ axis: "x", value: 20, label: "20%" }, { axis: "x", value: 25, label: "25%" }, { axis: "x", value: 30, label: "30%" }] }
WITH t AS (
  SELECT fare_amount, tip_amount,
         total_amount - tip_amount - coalesce(airport_fee, 0) AS pre_tip
  FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
  WHERE data_file_month = 10 AND payment_type = '1'
    AND fare_amount > 0 AND tip_amount > 0
    AND total_amount - tip_amount - coalesce(airport_fee, 0) > 0
), rates AS (
  SELECT 'Pre-tip bill (ex. airport fee)' AS base,
         round(100.0 * tip_amount / pre_tip)::int AS pct
  FROM t
  WHERE tip_amount / pre_tip BETWEEN 0.01 AND 0.40
  UNION ALL
  SELECT 'Meter fare only' AS base,
         round(100.0 * tip_amount / fare_amount)::int AS pct
  FROM t
  WHERE tip_amount / fare_amount BETWEEN 0.01 AND 0.40
)
SELECT pct, base,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY base), 2) AS share
FROM rates
GROUP BY ALL
ORDER BY pct, base;

/* md
It looks like the back-seat screen calculates its 20%, 25%, and 30% preset buttons on the **entire pre-tip bill** (fare, surcharges, taxes, tolls, and congestion surcharge), leaving out only the $1.25 airport fee. **55.1% of tipped yellow card riders** land right on 20% of that base, against 2.3% on meter fare alone, and green cabs show the same three spikes.

Because the preset screen nudges most card riders to 20%, differences in average tip across neighborhoods come down mainly to **how many riders leave zero**. Upper East Side North sees fewer than 2% zero tips on card rides, while East Harlem North and Central Harlem top 12%.
*/
;

-- @tip_zones [Average card tip % against zero-tip rate by pickup zone, October 2022]
-- scatter { x: "zero tip %", y: "avg tip %", color: "borough", xLabel: "Zero-tip card rides (%)", yLabel: "Average tip (% of pre-tip bill)" }
SELECT z.zone_name AS zone, z.borough,
       round(100.0 * count(*) FILTER (y.tip_amount = 0) / count(*), 2) AS "zero tip %",
       round(100.0 * avg(y.tip_amount
         / (y.total_amount - y.tip_amount - coalesce(y.airport_fee, 0))), 2)
         AS "avg tip %"
FROM google.new_york_taxi_trips.tlc_yellow_trips_2022 y
JOIN google.new_york_taxi_trips.taxi_zone_geom z ON y.pickup_location_id = z.zone_id
WHERE y.data_file_month = 10 AND y.payment_type = '1'
  AND y.fare_amount > 0 AND y.total_amount - y.tip_amount - coalesce(y.airport_fee, 0) > 0
  AND y.tip_amount / (y.total_amount - y.tip_amount - coalesce(y.airport_fee, 0)) <= 1.0
GROUP BY ALL
HAVING count(*) >= 2000
ORDER BY "avg tip %" DESC;

/* md
## 5. Nightlife has a zip code

Every neighborhood keeps its own clock. On the **Lower East Side**, more than half of all yellow pickups happen between 10 PM and 4 AM, and over a third happen after midnight. The East Village follows close behind, while the Upper East Side peaks in the morning and afternoon and JFK climbs into the evening.
*/
;

-- @nightlife [When five neighborhoods hail a cab, 6,000 sampled yellow rides, Oct 2022]
-- ridgeline { x: "hour", color: "zone", xLabel: "Hour of the day" }
SELECT zone, hour
FROM (
  SELECT z.zone_name AS zone,
         hour(y.pickup_datetime) + minute(y.pickup_datetime) / 60.0 AS hour
  FROM google.new_york_taxi_trips.tlc_yellow_trips_2022 y
  JOIN google.new_york_taxi_trips.taxi_zone_geom z ON y.pickup_location_id = z.zone_id
  WHERE y.data_file_month = 10
    AND y.pickup_location_id IN ('148', '79', '230', '237', '132')
) USING SAMPLE reservoir(6000 ROWS) REPEATABLE (7);

/* md
## 6. The blizzard of January 29

A control chart knows nothing about the weather, yet it picks out the **nor'easter of January 29, 2022** at a glance. Rides had been climbing past 95,000 a day before dropping to **34,388** on that Saturday, well below the three-sigma lower limit.
*/
;

-- @blizzard [Yellow rides per day, January 2022, with 3-sigma limits]
-- control { x: "day", y: "rides" }
SELECT pickup_datetime::date AS day, count(*) AS rides
FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
WHERE data_file_month = 1
  AND pickup_datetime >= '2022-01-01' AND pickup_datetime < '2022-02-01'
GROUP BY ALL
ORDER BY day;

/* md
## 7. Negative fares are refunds, and strange rows hide in the meter

Across January to November, **225,608 yellow rows carry a negative fare**. Nearly every single one (99.99%) comes from Vendor 2. In October, 99.9% of them pair with a positive row of the same amount, pickup time and zone: they are voided or refunded rides, mostly logged as disputes, no-charge trips, or cash reversals.
*/
;

-- @refunds [Negative-fare yellow rides by payment type, Jan to Nov 2022]
-- donut { x: "kind", y: "rides" }
SELECT CASE payment_type
         WHEN '4' THEN 'Dispute'
         WHEN '3' THEN 'No charge'
         WHEN '2' THEN 'Cash'
         WHEN '1' THEN 'Card'
         ELSE 'Other'
       END AS kind,
       count(*) AS rides
FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
WHERE fare_amount < 0
GROUP BY ALL
ORDER BY rides DESC;

/* md
Other glitches are wilder. One disputed 3.3-mile ride in January lists a **$401,092.32** fare. In June, Vendor 2 logged **57 cash rides** clustered between $6,957.50 and $7,037.50. Eighteen trips with payment code `0` report distances past **300,000 miles**, farther than the moon, for normal fares.
*/
;

-- @strange [Top three extreme fares and distances in yellow 2022]
WITH claims AS (
  SELECT data_file_month AS month, payment_type,
         UNNEST([{'record': 'Highest fare ($)', 'value': fare_amount::double},
                 {'record': 'Longest trip (miles)', 'value': trip_distance::double}],
                recursive := true)
  FROM google.new_york_taxi_trips.tlc_yellow_trips_2022
  WHERE fare_amount > 10000 OR trip_distance > 300000
)
SELECT record, round(value, 2) AS value, month, payment_type AS "payment code"
FROM claims
QUALIFY row_number() OVER (PARTITION BY record ORDER BY value DESC) <= 3
ORDER BY record, value DESC;

/* md
## 8. Pick a neighborhood, see its day

Choose any of ten contrasting zones below to see its hourly pulse in October 2022, split between weekdays and weekends. On the **Lower East Side**, weekend pickups surge to **nearly 300 an hour at 1 AM** as bars empty out, more than seven times the weekday pace, while early mornings barely register.
*/
;

/* input
name: zone
label: Neighborhood
type: dropdown
options: ['Lower East Side', 'JFK Airport', 'Upper East Side South', 'Times Sq/Theatre District', 'Penn Station/Madison Sq West', 'Midtown Center', 'East Harlem North', 'LaGuardia Airport', 'West Village', 'Financial District North']
default: Lower East Side
*/
;

-- @zone_day [Average pickups per day by hour for the selected zone, October 2022]
-- line { x: "hour", y: "rides per day", color: "day type", xLabel: "Hour of the day" }
SELECT hour(y.pickup_datetime) AS hour,
       if(isodow(y.pickup_datetime) < 6, 'Weekday', 'Weekend') AS "day type",
       round(count(*) / count(DISTINCT y.pickup_datetime::date)::double, 1)
         AS "rides per day"
FROM google.new_york_taxi_trips.tlc_yellow_trips_2022 y
JOIN google.new_york_taxi_trips.taxi_zone_geom z ON y.pickup_location_id = z.zone_id
WHERE y.data_file_month = 10 AND z.zone_name = {{zone}}
  AND y.pickup_datetime >= '2022-10-01' AND y.pickup_datetime < '2022-11-01'
GROUP BY ALL
ORDER BY hour, "day type";

-- @zone_dest [Top 10 dropoff zones from the selected zone, October 2022]
-- bar { x: "destination", y: "rides", sort: "none" }
SELECT dz.zone_name AS destination, count(*) AS rides
FROM google.new_york_taxi_trips.tlc_yellow_trips_2022 y
JOIN google.new_york_taxi_trips.taxi_zone_geom pz ON y.pickup_location_id = pz.zone_id
JOIN google.new_york_taxi_trips.taxi_zone_geom dz ON y.dropoff_location_id = dz.zone_id
WHERE y.data_file_month = 10 AND pz.zone_name = {{zone}}
GROUP BY ALL
ORDER BY rides DESC
LIMIT 10;

/* md
**Try next:** switch the neighborhood dropdown to **Midtown Center** or **JFK Airport** to compare a commuter hub and an airport against the Lower East Side, or swap `tlc_yellow_trips_2022` for `tlc_green_trips_2022` in the tip button chart (`payment_type = '1.0'`).

Data: [NYC Taxi and Limousine Commission](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page), published as public Iceberg tables by Google.
*/
;
