/* md
# The world's weather in 2023

Every day, about eleven thousand weather stations file a summary of their skies: mean, high and low temperature, rain, snow, wind, fog and thunder. In 2023 that came to **4,038,747 daily reports** across 236 countries and territories, joined here with the station catalog.

The raw table stores temperatures in Fahrenheit and uses sentinels (`9999.9`, `999.9`, `99.99`) for missing values. Below we strip those sentinels and work in Celsius (`(f - 32) * 5 / 9`), showing Fahrenheit beside the extremes. Checking the key first confirms **zero duplicate rows** per `(stn, wban, date)`, though 20,914 reports lack a coordinate match in the station table.

Run a cell with *Ctrl* or *Cmd* and *Enter*, edit any query, or press **App** at the top to read the charts without the SQL.
*/
;

-- @overview [2023 in four numbers]
-- metric { y: ["daily reports", "stations", "countries", "40 C+ station-days"] }
SELECT count(*) AS "daily reports",
       count(DISTINCT (g.stn, g.wban)) AS stations,
       count(DISTINCT s.country) AS countries,
       count(*) FILTER (g.max >= 104 AND g.max < 9999) AS "40 C+ station-days"
FROM google.noaa_gsod.gsod2023 g
LEFT JOIN google.noaa_gsod.stations s
  ON g.stn = s.usaf AND g.wban = s.wban;

-- @station_map [3,500 active stations by annual mean temperature, 2023 (C)]
-- scatter { x: "lon", y: "lat", color: "band", xLabel: "Longitude", yLabel: "Latitude" }
WITH active AS (
  SELECT stn, wban, avg(temp) AS avg_f
  FROM google.noaa_gsod.gsod2023
  WHERE temp < 9999
  GROUP BY ALL
  HAVING count(*) >= 180
)
SELECT round(s.lon, 2) AS lon, round(s.lat, 2) AS lat,
       CASE
         WHEN a.avg_f < 32 THEN '1 Below 0 C'
         WHEN a.avg_f < 50 THEN '2 0 to 10 C'
         WHEN a.avg_f < 68 THEN '3 10 to 20 C'
         ELSE '4 Above 20 C'
       END AS band
FROM active a
JOIN google.noaa_gsod.stations s
  ON a.stn = s.usaf AND a.wban = s.wban
WHERE s.lat IS NOT NULL AND s.lon IS NOT NULL
  AND NOT (s.lat = 0 AND s.lon = 0)
USING SAMPLE reservoir(3500 ROWS) REPEATABLE (7);

/* md
Plot longitude against latitude and the continents draw themselves from thermometers alone. You can also see the network's blind spots: Europe and North America are packed tight, while the oceans, the Sahara and central Amazonia are nearly empty.

## 1. Why the "global" mean peaks in July

Average every reading on Earth by month and the planet looks more than 16 C warmer in July (21.7 C) than in January (5.4 C). That swing is mostly **a sampling bias**: 84.6% of all reports come from the Northern Hemisphere (10,239 stations) and only 15.4% from the Southern Hemisphere (2,000 stations). Split the two halves and they mirror each other, crossing at 19.3 C in September.
*/
;

-- @hemispheres [Monthly mean temperature: all stations vs each hemisphere, 2023 (C)]
-- line { x: "month", y: ["All stations", "Northern", "Southern"], yLabel: "Mean C" }
SELECT date_trunc('month', g.date)::date AS month,
       round((avg(g.temp) - 32) * 5 / 9, 1) AS "All stations",
       round((avg(g.temp) FILTER (s.lat >= 0) - 32) * 5 / 9, 1) AS "Northern",
       round((avg(g.temp) FILTER (s.lat < 0) - 32) * 5 / 9, 1) AS "Southern"
FROM google.noaa_gsod.gsod2023 g
JOIN google.noaa_gsod.stations s
  ON g.stn = s.usaf AND g.wban = s.wban
WHERE g.temp < 9999 AND s.lat IS NOT NULL
  AND NOT (s.lat = 0 AND s.lon = 0)
GROUP BY ALL
ORDER BY month;

/* md
Slice the globe into 15-degree latitude bands and the geometry of the seasons jumps off the grid. **The tropics barely budge all year** (staying between 25.2 C and 28.9 C), while the high Arctic swings 27.7 C and the far Antarctic band drops to -45.1 C in winter.
*/
;

-- @seasons [Mean temperature by 15-degree latitude band and month, 2023 (C)]
-- heatmap { x: "month", y: "band", value: "avg C" }
WITH st AS (
  SELECT usaf, wban, floor(lat / 15)::int * 15 AS lat_bin
  FROM google.noaa_gsod.stations
  WHERE lat IS NOT NULL AND NOT (lat = 0 AND lon = 0)
), bins(lat_bin, band) AS (
  VALUES (75, '01 75N to 90N'), (60, '02 60N to 75N'),
         (45, '03 45N to 60N'), (30, '04 30N to 45N'),
         (15, '05 15N to 30N'), (0, '06 0 to 15N'),
         (-15, '07 15S to 0'), (-30, '08 30S to 15S'),
         (-45, '09 45S to 30S'), (-60, '10 60S to 45S'),
         (-75, '11 75S to 60S'), (-90, '12 90S to 75S')
)
SELECT g.mo AS month, b.band,
       round((avg(g.temp) - 32) * 5 / 9, 1) AS "avg C"
FROM google.noaa_gsod.gsod2023 g
JOIN st s ON g.stn = s.usaf AND g.wban = s.wban
JOIN bins b ON s.lat_bin = b.lat_bin
WHERE g.temp < 9999
GROUP BY g.mo, b.band
ORDER BY b.band, g.mo;

/* md
## 2. The hottest place on Earth was in Alaska?

Ask the table for the five hottest and five coldest readings of 2023. At the cold end everything looks right: **Vostok and Concordia in Antarctica** hit -82.0 C (-115.6 F) and -81.8 C (-115.2 F) during the polar winter. At the hot end, the top three readings of the year all come from St. George Airport at 56.6 N in the Bering Sea, claiming **54.4 C (129.9 F)**.
*/
;

-- @extremes [Top five hottest highs and coldest lows in 2023, before cleaning]
WITH ranked AS (
  SELECT 'Hottest high' AS record, g.date, trim(s.name) AS station,
         s.country, round(s.lat, 1) AS lat,
         round((g.max - 32) * 5 / 9, 1) AS "temp C", g.max AS "temp F",
         row_number() OVER (ORDER BY g.max DESC, g.date) AS rn
  FROM google.noaa_gsod.gsod2023 g
  JOIN google.noaa_gsod.stations s
    ON g.stn = s.usaf AND g.wban = s.wban
  WHERE g.max < 9999
  UNION ALL
  SELECT 'Coldest low', g.date, trim(s.name), s.country, round(s.lat, 1),
         round((g.min - 32) * 5 / 9, 1), g.min,
         row_number() OVER (ORDER BY g.min ASC, g.date)
  FROM google.noaa_gsod.gsod2023 g
  JOIN google.noaa_gsod.stations s
    ON g.stn = s.usaf AND g.wban = s.wban
  WHERE g.min < 9999
)
SELECT record, date, station, country, lat, "temp C", "temp F"
FROM ranked
WHERE rn <= 5
ORDER BY record DESC, rn;

/* md
Plot St. George Island's whole year and the story is clear. From January to April it behaves like the chilly Bering Sea island it is, hovering near freezing. In May **the sensor goes wild**, swinging from -18 C to +54 C over the summer before cutting out completely in September and returning to normal in October. Set that station aside and the top of the table is a three-way tie at 52.0 C (125.6 F): **Basrah (Iraq), Aghajari (Iran) and Hurghada (Egypt)**, with Death Valley's Stovepipe Wells close behind at 51.3 C (124.3 F).
*/
;

-- @st_george [St. George Island, Alaska (703835): daily mean and high in 2023 (C)]
-- line { x: "date", y: ["daily high C", "daily mean C"], yLabel: "Temp C" }
SELECT date,
       round((max - 32) * 5 / 9, 1) AS "daily high C",
       round((temp - 32) * 5 / 9, 1) AS "daily mean C"
FROM google.noaa_gsod.gsod2023
WHERE stn = '703835' AND wban = '25628'
  AND temp < 9999 AND max < 9999
ORDER BY date;

/* md
## 3. From the steadiest climate to the wildest

Across all full-year stations, the steadiest daily mean on Earth belongs to **Yap International Airport in Micronesia**: an average of 27.8 C with a standard deviation of just 0.69 C (1.24 F), staying within a 3.9 C band all year. At the other extreme sits **Oymyakon in eastern Siberia**, with a standard deviation of 24.6 C (44.4 F) and daily lows and highs spanning 92.7 C (-59.7 C to +33.0 C). Put seven stations side by side in a box plot and the contrast is unmistakable.
*/
;

-- @city_spread [Daily mean temperature spread across seven climates, 2023 (C)]
-- box { x: "city", y: "temp C", sort: "none", yLabel: "Daily mean C" }
WITH picks(ord, stn, wban, city) AS (
  VALUES (1, '914130', '40308', '1 Yap'),
         (2, '486980', '99999', '2 Singapore'),
         (3, '947670', '99999', '3 Sydney'),
         (4, '037720', '99999', '4 London'),
         (5, '725053', '94728', '5 New York'),
         (6, '702610', '26411', '6 Fairbanks'),
         (7, '246880', '99999', '7 Oymyakon')
)
SELECT p.city, round((g.temp - 32) * 5 / 9, 1) AS "temp C"
FROM google.noaa_gsod.gsod2023 g
JOIN picks p ON g.stn = p.stn AND g.wban = p.wban
WHERE g.temp < 9999
  AND g.stn IN ('914130', '486980', '947670', '037720', '725053', '702610', '246880')
ORDER BY p.ord, g.date;

/* md
## 4. The long heat of summer 2023

In July 2023, global temperatures broke records across the Northern Hemisphere. `MATCH_RECOGNIZE` scans daily highs like a regular expression to find every unbroken run of five or more days at or above 40 C (104 F) across five hot cities. **Basrah stayed at or above 40 C for 130 days straight**, Kuwait for 126 days, and Phoenix for 65 days straight (including all 31 days of July at or above 110 F / 43.3 C).
*/
;

-- @heat_streaks [Unbroken runs of 40 C+ daily highs in five cities, 2023]
WITH cities(stn, wban, city) AS (
  VALUES ('406890', '99999', 'Basrah'),
         ('405820', '99999', 'Kuwait'),
         ('722780', '23183', 'Phoenix'),
         ('623660', '99999', 'Cairo'),
         ('947670', '99999', 'Sydney')
), daily AS (
  SELECT c.city, g.date, round((g.max - 32) * 5 / 9, 1) AS max_c,
         g.max AS max_f
  FROM google.noaa_gsod.gsod2023 g
  JOIN cities c ON g.stn = c.stn AND g.wban = c.wban
  WHERE g.max < 9999
)
SELECT city, "from", "to", days, "peak C", "peak F"
FROM daily MATCH_RECOGNIZE (
  PARTITION BY city
  ORDER BY date
  MEASURES first(date) AS "from", last(date) AS "to", count(*) AS days,
           round(max(max_c), 1) AS "peak C",
           round(max(max_f), 1) AS "peak F"
  PATTERN (hot{5,})
  DEFINE hot AS max_c >= 40
)
ORDER BY days DESC;

/* md
A control chart counts how many stations worldwide hit 40 C (104 F) on each day of July 2023. The curve climbs steeply after July 9 and **spikes to 565 stations on July 18**, breaking above the upper control limit during the peak of the mid-July heat domes across North America, southern Europe and Asia.
*/
;

-- @july_heat [Stations hitting 40 C or hotter each day, July 2023]
-- control { x: "day", y: "stations" }
SELECT date AS day, count(*) AS stations
FROM google.noaa_gsod.gsod2023
WHERE date BETWEEN '2023-07-01' AND '2023-07-31'
  AND max >= 104 AND max < 9999
GROUP BY ALL
ORDER BY day;

/* md
## 5. Deluges, thunder, fog and winter snow

Precipitation in GSOD is recorded in inches (`99.99` when missing). Convert to millimeters and **nine of the ten wettest single station-days of 2023 exceed 400 mm** (nearly 16 inches) in 24 hours, led by Beihai in southern China (480 mm on October 19) and Jakarta's Halim Perdanakusuma airport (479 mm on April 14). Both Laoag (414 mm) and Vigan (391 mm) in the northern Philippines hit the top ten on July 27 as Typhoon Doksuri swept past Luzon.
*/
;

-- @wettest [Ten wettest single station-days of 2023 (mm of rain)]
-- bar { x: "place", y: "mm", sort: "none", labels: "mm" }
SELECT CASE g.stn
         WHEN '596440' THEN 'Beihai Oct 19'
         WHEN '967495' THEN 'Jakarta Apr 14'
         WHEN '430630' THEN 'Pune Jul 21'
         WHEN '673230' THEN 'Inhambane Feb 6'
         WHEN '801100' THEN 'Medellin Nov 19'
         WHEN '982230' THEN 'Laoag Jul 27'
         WHEN '803150' THEN 'Neiva Apr 6'
         WHEN '488550' THEN 'Da Nang ' || strftime(g.date, '%b %d')
         WHEN '975600' THEN 'Biak Nov 6'
         WHEN '982220' THEN 'Vigan Jul 27'
         ELSE trim(s.name)
       END AS place,
       round(g.prcp * 25.4) AS mm
FROM google.noaa_gsod.gsod2023 g
JOIN google.noaa_gsod.stations s
  ON g.stn = s.usaf AND g.wban = s.wban
WHERE g.prcp < 99.99
ORDER BY g.prcp DESC
LIMIT 10;

/* md
The daily weather flags trace the planet's seasonal machinery across all 4 million reports. **Snow and thunder trade places** through the year: snow peaks in January at 55,139 station-days while thunder peaks in July at 31,234. Fog stays steadier all year, led by coastal Trujillo in Peru (359 foggy days) and cloud-wrapped mountain summits like Mt. Washington (320 days), where an Arctic blast on February 3 and 4 also brought -44.0 C (-47.2 F) temperatures and 99-knot gusts. Thunder concentrates near the equator: Douala in Cameroon logged 264 thunder days and Brunei 259.
*/
;

-- @events [Monthly station-days with snow, fog and thunder, 2023]
-- area { x: "month", y: ["snow", "fog", "thunder"], stacked: false }
SELECT date_trunc('month', date)::date AS month,
       count(*) FILTER (snow_ice_pellets = '1') AS snow,
       count(*) FILTER (fog = '1') AS fog,
       count(*) FILTER (thunder = '1') AS thunder
FROM google.noaa_gsod.gsod2023
GROUP BY ALL
ORDER BY month;

/* md
## 6. Pick a city and read its whole year

Choose any of the eight cities below to inspect its 2023 calendar and its daily high-to-low temperature ribbon. Switch from **New York** to **Sydney** to watch summer and winter flip, to **Singapore** to see the band flatten, or to **Oymyakon** to watch the thermometer drop from +33 C to -60 C.
*/
;

/* input
name: city
label: City
type: dropdown
options: [New York, London, Tokyo, Sydney, Singapore, Phoenix, Reykjavik, Oymyakon]
default: New York
*/
;

-- @city_calendar [Daily mean temperature through 2023 for the chosen city (C)]
-- calendar-heatmap { x: "day", y: "mean C", weekStart: "monday" }
WITH cities(city, stn, wban) AS (
  VALUES ('New York', '725053', '94728'),
         ('London', '037720', '99999'),
         ('Tokyo', '476620', '99999'),
         ('Sydney', '947670', '99999'),
         ('Singapore', '486980', '99999'),
         ('Phoenix', '722780', '23183'),
         ('Reykjavik', '040300', '99999'),
         ('Oymyakon', '246880', '99999')
)
SELECT g.date AS day, round((g.temp - 32) * 5 / 9, 1) AS "mean C"
FROM google.noaa_gsod.gsod2023 g
JOIN cities c ON g.stn = c.stn AND g.wban = c.wban
WHERE c.city = {{city}} AND g.temp < 9999
ORDER BY g.date;

-- @city_band [Daily mean, high and low temperature for the chosen city, 2023 (C)]
-- line { x: "day", y: "mean C", lower: "low C", upper: "high C", interval: "band" }
WITH cities(city, stn, wban) AS (
  VALUES ('New York', '725053', '94728'),
         ('London', '037720', '99999'),
         ('Tokyo', '476620', '99999'),
         ('Sydney', '947670', '99999'),
         ('Singapore', '486980', '99999'),
         ('Phoenix', '722780', '23183'),
         ('Reykjavik', '040300', '99999'),
         ('Oymyakon', '246880', '99999')
)
SELECT g.date AS day,
       round((g.temp - 32) * 5 / 9, 1) AS "mean C",
       round((g.min - 32) * 5 / 9, 1) AS "low C",
       round((g.max - 32) * 5 / 9, 1) AS "high C"
FROM google.noaa_gsod.gsod2023 g
JOIN cities c ON g.stn = c.stn AND g.wban = c.wban
WHERE c.city = {{city}}
  AND g.temp < 9999 AND g.min < 9999 AND g.max < 9999
ORDER BY g.date;

/* md
**Try next:** switch the city dropdown above to **Phoenix** or **Oymyakon**, filter `tornado_funnel_cloud = '1'` to find the 260 funnel cloud reports of 2023, or check `sndp < 999` for the deepest Alpine snowpacks.

Data: [NOAA Global Surface Summary of the Day (GSOD) 2023](https://www.ncei.noaa.gov/access/metadata/landing-page/bin/iso?id=gov.noaa.ncdc:C00516), published as public Iceberg tables by Google.
*/
;
