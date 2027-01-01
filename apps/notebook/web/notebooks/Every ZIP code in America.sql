/* md
# Every ZIP code in America

In 1963 the Post Office divided the country into ten numbered zones so mail could move east to west by the first digit alone. This Census boundary table holds **33,791 ZIP Code Tabulation Areas (ZCTAs)** across all 50 states, DC, and five territories, with each area's coordinates, land, water, and boundary polygon.

These are geographic mail areas (`fips_class_code = 'B5'`), not PO-box or single-building ZIPs like `12345` or `20500`. Vast unpopulated stretches of Alaska and the Mountain West have no ZCTA at all, so the land area below totals **2.82 million square miles** rather than the country's full 3.53 million.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @totals [Postal America in four numbers]
-- metric { y: ["ZIP codes", "jurisdictions", "land, sq mi", "water, sq mi"] }
SELECT count(*) AS "ZIP codes",
       count(DISTINCT state_code) AS jurisdictions,
       round(sum(area_land_meters) / 2589988.11)::bigint AS "land, sq mi",
       round(sum(area_water_meters) / 2589988.11)::bigint AS "water, sq mi"
FROM google.geo_us_boundaries.zip_codes;

/* md
## 1. The map draws itself

Plot longitude on the x axis and latitude on the y axis, and **the map of the United States appears without a single shapefile**. Sampling 3,500 contiguous ZIP codes stays under the 4,000-point scatter limit while keeping every coastline, river valley, and mountain gap sharp.

Color by the first digit and the 1963 postal plan leaps out: **ten vertical bands sweeping from 0 in New England to 9 on the Pacific coast**, with pale gaps across Nevada, northern Maine, and the Rockies where hardly anybody lives.
*/
;

-- @map [3,500 sampled contiguous US ZIP codes, colored by first digit]
-- scatter { x: "lon", y: "lat", color: "digit", xLabel: "Longitude", yLabel: "Latitude" }
SELECT digit, lon, lat
FROM (
  SELECT left(zip_code, 1) AS digit,
         round(internal_point_lon, 3) AS lon,
         round(internal_point_lat, 3) AS lat
  FROM google.geo_us_boundaries.zip_codes
  WHERE state_code NOT IN ('AK', 'HI', 'PR', 'VI', 'GU', 'MP', 'AS')
) USING SAMPLE reservoir(3500 ROWS) REPEATABLE (7)
ORDER BY digit;

/* md
## 2. How the first digit marches west

A box plot of longitude across the ten digits confirms the east-to-west march, with two small twists in the middle: **digit 5** (Minnesota to Montana) stretches farther west than **digit 6** (Illinois to Kansas), and **digit 4** sits slightly east of **digit 3**. Notice too how tight the eastern bands (`0`, `1`, `2`) are compared with the wide sweep of `5` and `8`.
*/
;

-- @westward [Longitude of contiguous US ZIP codes by first digit (degrees, 8,000 sampled)]
-- box { x: "digit", y: "lon", yLabel: "Longitude (degrees)", showOutliers: false }
SELECT digit, lon
FROM (
  SELECT left(zip_code, 1) AS digit,
         round(internal_point_lon, 2) AS lon
  FROM google.geo_us_boundaries.zip_codes
  WHERE state_code NOT IN ('AK', 'HI', 'PR', 'VI', 'GU', 'MP', 'AS')
) USING SAMPLE reservoir(8000 ROWS) REPEATABLE (7)
ORDER BY digit;

/* md
## 3. Which numbers exist, and the one block that is empty

Only a third of the 100,000 possible five-digit numbers exist here. Lay out the first two digits as a 10-by-10 grid (`00xxx` through `99xxx`) and the Postal Service's numbering density jumps off the page.

The fullest thousand-block is **62xxx** in southern Illinois (**541** codes), ahead of **15xxx** around Pittsburgh (**512**). One square is completely blank: **09xxx has zero rows**, because those numbers belong to overseas military mail rather than domestic land.
*/
;

-- @prefix_grid [ZIP codes in each two-digit prefix block (00xxx to 99xxx)]
-- heatmap { x: "second digit", y: "first digit", value: "zips" }
WITH digits AS (
  SELECT unnest(range(0, 10))::varchar AS d
), grid AS (
  SELECT a.d AS d1, b.d AS d2
  FROM digits a CROSS JOIN digits b
)
SELECT g.d1 AS "first digit", g.d2 AS "second digit", count(z.zip_code) AS zips
FROM grid g
LEFT JOIN google.geo_us_boundaries.zip_codes z
  ON left(z.zip_code, 1) = g.d1 AND substr(z.zip_code, 2, 1) = g.d2
GROUP BY ALL
ORDER BY "first digit", "second digit";

/* md
## 4. Giants of the West, postage stamps of the East

A ZIP code in the Mountain West is a different creature from one on the East Coast. The median ZIP code in **Montana covers 261.7 square miles**, more than two thousand times the **0.12 square miles** of a typical ZIP code in **DC**.

Look at the cumulative curves below too: half of all Northeast (`0xxxx`) ZIP codes fit inside **15.3 square miles**, while in the Mountain West (`8xxxx`) the median is **90.3 square miles** and a quarter stretch past **270 square miles**.
*/
;

-- @area_by_state [Median ZIP code land area (sq mi): largest 6 and smallest 6 jurisdictions]
-- bar { x: "state", y: "median sq mi", sort: "none" }
SELECT CASE WHEN state_code = 'DC' THEN 'DC' ELSE state_name END AS state,
       round(median(area_land_meters) / 2589988.11, 2) AS "median sq mi"
FROM google.geo_us_boundaries.zip_codes
GROUP BY ALL
QUALIFY row_number() OVER (ORDER BY "median sq mi" DESC) <= 6
  OR row_number() OVER (ORDER BY "median sq mi" ASC) <= 6
ORDER BY "median sq mi" DESC;

-- @area_ecdf [Cumulative share of ZIP codes by land area (sq mi, up to 400 sq mi)]
-- ecdf { x: "sq mi", color: "zone", xLabel: "Land area (sq mi)" }
SELECT zone, "sq mi"
FROM (
  SELECT CASE left(zip_code, 1)
           WHEN '0' THEN '0 Northeast'
           WHEN '4' THEN '4 Midwest'
           WHEN '8' THEN '8 Mountain'
           ELSE '9 Pacific' END AS zone,
         round(area_land_meters / 2589988.11, 2) AS "sq mi"
  FROM google.geo_us_boundaries.zip_codes
  WHERE left(zip_code, 1) IN ('0', '4', '8', '9')
    AND state_code NOT IN ('AK', 'HI', 'PR', 'VI', 'GU', 'MP', 'AS')
    AND area_land_meters <= 400 * 2589988.11
) USING SAMPLE reservoir(6000 ROWS) REPEATABLE (7);

/* md
## 5. The edges and the centers of the country

One pass over the table with `arg_max` and `arg_min` collects every extreme and both centers of the contiguous US. Crossing the International Date Line puts **96950 (Talafofo, Northern Mariana Islands)** at **145.75 degrees east**, while **96799 (Si'ufaga, American Samoa)** is the only ZIP code in the Southern Hemisphere (**14.32 degrees south**).

The size and water extremes are just as sharp: **99557 (Lime Village, Alaska)** spans **13,680 square miles** of land, while **38503 (Cookeville, Tennessee)** covers **0.0014 square miles** (less than an acre), and **04003** in Maine is **95.0% water**. Finally, compare the two centers of the contiguous 48 states: the unweighted average of all ZIP codes lands near St. Louis (**63045, Bridgeton, MO**), while weighting by land area pulls it almost 400 miles west to **67467 (Ada, KS)**.
*/
;

-- @extremes [Geographic extremes, size records, and centers of the country]
WITH base AS (
  SELECT zip_code, coalesce(city, '(no city)') AS place, state_code,
         internal_point_lat AS lat, internal_point_lon AS lon,
         area_land_meters / 2589988.11 AS land_mi2,
         area_water_meters / 2589988.11 AS water_mi2,
         100.0 * area_water_meters / (area_land_meters + area_water_meters) AS water_pct,
         state_code NOT IN ('AK', 'HI', 'PR', 'VI', 'GU', 'MP', 'AS') AS contig
  FROM google.geo_us_boundaries.zip_codes
), c AS (
  SELECT avg(lat) FILTER (contig) AS u_lat, avg(lon) FILTER (contig) AS u_lon,
         sum(lat * land_mi2) FILTER (contig) / sum(land_mi2) FILTER (contig) AS w_lat,
         sum(lon * land_mi2) FILTER (contig) / sum(land_mi2) FILTER (contig) AS w_lon
  FROM base
), agg AS (
  SELECT [
    {'record': 'Farthest north', 'zip': arg_max(b.zip_code, b.lat),
     'place': arg_max(b.place || ', ' || b.state_code, b.lat),
     'detail': round(max(b.lat), 2)::varchar || ' N'},
    {'record': 'Farthest south', 'zip': arg_min(b.zip_code, b.lat),
     'place': arg_min(b.place || ', ' || b.state_code, b.lat),
     'detail': round(abs(min(b.lat)), 2)::varchar || ' S'},
    {'record': 'Farthest west (lon)', 'zip': arg_min(b.zip_code, b.lon),
     'place': arg_min(b.place || ', ' || b.state_code, b.lon),
     'detail': round(abs(min(b.lon)), 2)::varchar || ' W'},
    {'record': 'Farthest east (lon)', 'zip': arg_max(b.zip_code, b.lon),
     'place': arg_max(b.place || ', ' || b.state_code, b.lon),
     'detail': round(max(b.lon), 2)::varchar || ' E'},
    {'record': 'Largest land area', 'zip': arg_max(b.zip_code, b.land_mi2),
     'place': arg_max(b.place || ', ' || b.state_code, b.land_mi2),
     'detail': round(max(b.land_mi2))::bigint::varchar || ' sq mi'},
    {'record': 'Smallest land area', 'zip': arg_min(b.zip_code, b.land_mi2),
     'place': arg_min(b.place || ', ' || b.state_code, b.land_mi2),
     'detail': round(min(b.land_mi2), 4)::varchar || ' sq mi'},
    {'record': 'Most water area', 'zip': arg_max(b.zip_code, b.water_mi2),
     'place': arg_max(b.place || ', ' || b.state_code, b.water_mi2),
     'detail': round(max(b.water_mi2))::bigint::varchar || ' sq mi'},
    {'record': 'Highest water share', 'zip': arg_max(b.zip_code, b.water_pct),
     'place': arg_max(b.place || ', ' || b.state_code, b.water_pct),
     'detail': round(max(b.water_pct), 1)::varchar || '% water'},
    {'record': 'Mean ZIP center (48+DC)',
     'zip': arg_min(b.zip_code, pow(b.lat - c.u_lat, 2) + pow(b.lon - c.u_lon, 2)),
     'place': arg_min(b.place || ', ' || b.state_code,
       pow(b.lat - c.u_lat, 2) + pow(b.lon - c.u_lon, 2)),
     'detail': round(any_value(c.u_lat), 2)::varchar || ', '
       || round(any_value(c.u_lon), 2)::varchar},
    {'record': 'Land-weighted center (48+DC)',
     'zip': arg_min(b.zip_code, pow(b.lat - c.w_lat, 2) + pow(b.lon - c.w_lon, 2)),
     'place': arg_min(b.place || ', ' || b.state_code,
       pow(b.lat - c.w_lat, 2) + pow(b.lon - c.w_lon, 2)),
     'detail': round(any_value(c.w_lat), 2)::varchar || ', '
       || round(any_value(c.w_lon), 2)::varchar}
  ] AS rows
  FROM base b CROSS JOIN c
)
SELECT unnest(rows, recursive := true)
FROM agg;

/* md
## 6. Greenville beats Springfield

Many rural ZIP codes have `city IS NULL` because they cover unincorporated land. The rest include Census place labels (`city`, `town`, `village`, `CDP`), so `regexp_replace` strips those suffixes before counting how many states share a name.

Pop culture bets on Springfield, which appears in **17 states** (51 ZIP codes). The true champions are **Greenville and Clinton**, tied at **23 states** each, just ahead of **Madison and Franklin (22)**.
*/
;

-- @cities [Most repeated place names across states, after stripping Census suffixes]
-- bar { x: "place", y: "states", sort: "none", labels: "states" }
WITH clean AS (
  SELECT regexp_replace(city, ' (city|town|village|CDP|borough|municipality).*$', '') AS place,
         state_code
  FROM google.geo_us_boundaries.zip_codes
  WHERE city IS NOT NULL
)
SELECT place, count(DISTINCT state_code) AS states, count(*) AS zips
FROM clean
GROUP BY ALL
ORDER BY states DESC, zips DESC
LIMIT 12;

/* md
## 7. Neighbors separated by a postal canyon

Because ZIP codes step by 10,000 across regional borders, two towns across a river can sit miles apart on Earth and tens of thousands apart on paper. Bucketing coordinates into a half-degree grid finds every pair under five miles apart in about two seconds.

The widest jump in the contiguous US crosses the Mississippi River: **38113 in Memphis, Tennessee** and **72301 in West Memphis, Arkansas** are **3.03 miles apart** yet separated by **34,188** numbers. Across the Ohio River, Hartford City, WV (`25247`) and Syracuse, OH (`45779`) sit barely **1.02 miles** apart with a **20,532** gap.
*/
;

-- @neighbors [Largest ZIP number jumps between neighbors under 5 miles apart, by border]
-- bar { x: "border pair", y: "ZIP gap", sort: "none", labels: "miles" }
WITH pts AS (
  SELECT zip_code, zip_code::int AS znum, coalesce(city, '(no city)') AS city, state_code,
         internal_point_lat AS lat, internal_point_lon AS lon,
         floor(internal_point_lat * 2)::int AS glat,
         floor(internal_point_lon * 2)::int AS glon
  FROM google.geo_us_boundaries.zip_codes
  WHERE state_code NOT IN ('AK', 'HI', 'PR', 'VI', 'GU', 'MP', 'AS')
), pairs AS (
  SELECT a.zip_code || '-' || b.zip_code || ' (' || a.state_code || '/' || b.state_code || ')'
           AS "border pair",
         a.city || ' / ' || b.city AS places,
         a.state_code AS st_a, b.state_code AS st_b,
         abs(a.znum - b.znum) AS "ZIP gap",
         round(7918 * asin(sqrt(
           pow(sin(radians(b.lat - a.lat) / 2), 2)
           + cos(radians(a.lat)) * cos(radians(b.lat))
           * pow(sin(radians(b.lon - a.lon) / 2), 2))), 2) AS miles
  FROM pts a
  JOIN pts b ON b.glat BETWEEN a.glat - 1 AND a.glat + 1
    AND b.glon BETWEEN a.glon - 1 AND a.glon + 1
    AND a.zip_code < b.zip_code
)
SELECT "border pair", "ZIP gap", miles::varchar || ' mi' AS miles, places
FROM pairs
WHERE miles < 5
QUALIFY row_number() OVER (PARTITION BY least(st_a, st_b), greatest(st_a, st_b)
  ORDER BY "ZIP gap" DESC) = 1
ORDER BY "ZIP gap" DESC
LIMIT 10;

/* md
## 8. Palindromes, 44444, and the polygons behind the dots

Split each five-digit code into characters and count unique digits with `list_unique`: just over half of all ZIP codes use **four distinct digits (17,220)**, while **10,384** use five different digits and **365** get by on two. Exactly **one** geographic ZIP code repeats the same digit five times: **44444** in Newton Falls, Ohio.

Alongside it, the table holds **324 palindromes** (`01010` to `98589`), **39** codes with four identical digits in a row, and **four** five-digit straight runs (`23456` in VA, `43210` and `45678` in OH, and `76543` in TX).
*/
;

-- @digit_variety [ZIP codes by number of distinct digits]
-- donut { x: "digits", y: "zips" }
SELECT list_unique(string_split(zip_code, ''))::varchar || ' distinct' AS digits,
       count(*) AS zips,
       min(zip_code) AS lowest,
       max(zip_code) AS highest
FROM google.geo_us_boundaries.zip_codes
GROUP BY ALL
ORDER BY digits;

-- @patterns [Palindromes, repeated digits, and straight runs]
SELECT 'Palindrome (01010, 98589, ...)' AS pattern, count(*) AS zips,
       min(zip_code) || ' to ' || max(zip_code) AS examples
FROM google.geo_us_boundaries.zip_codes
WHERE zip_code = reverse(zip_code)
UNION ALL
SELECT 'All five digits identical', count(*),
       string_agg(zip_code || ' ' || coalesce(city, '(no city)') || ', ' || state_code, ', ')
FROM google.geo_us_boundaries.zip_codes
WHERE list_unique(string_split(zip_code, '')) = 1
UNION ALL
SELECT 'Four identical digits in a row', count(*),
       min(zip_code) || ', ..., ' || max(zip_code)
FROM google.geo_us_boundaries.zip_codes
WHERE regexp_matches(zip_code, '0000|1111|2222|3333|4444|5555|6666|7777|8888|9999')
UNION ALL
SELECT 'Straight run (ascending or descending)', count(*),
       string_agg(zip_code || ' (' || state_code || ')', ', ' ORDER BY zip_code)
FROM google.geo_us_boundaries.zip_codes
WHERE zip_code IN ('01234', '12345', '23456', '34567', '45678', '56789',
                   '98765', '87654', '76543', '65432', '54321', '43210');

/* md
Every row also carries a Well-Known Text boundary polygon in `zip_code_geom`. Reading that column for the whole table is heavy, so we peek at five rows with `LIMIT 5` and parse each WKT string once with `st_geomfromtext`. Even small Nebraska villages like **Belmar (69147)** take **2,294 vertices** and **53 KB** of WKT to trace their lake and river borders, while **Dixon (68732)** takes **388**.
*/
;

-- @polygons [Polygon vertex counts and WKT size for five ZIP codes]
-- bar { x: "label", y: "vertices", sort: "none", labels: "vertices" }
WITH sample AS (
  SELECT zip_code, city, state_code, zip_code_geom AS wkt
  FROM google.geo_us_boundaries.zip_codes
  LIMIT 5
), parsed AS (
  SELECT zip_code || ' ' || state_code AS label, city, wkt,
         st_geomfromtext(wkt) AS g
  FROM sample
)
SELECT label, city,
       st_geometrytype(g) AS geometry,
       strlen(wkt) AS "WKT bytes",
       strlen(wkt) - strlen(replace(wkt, ',', '')) + 1 AS vertices,
       round(st_xmax(g) - st_xmin(g), 3) AS "lon span"
FROM parsed;

/* md
## 9. How far is America from your ZIP code?

Pick a starting ZIP code below. Both cells parse `internal_point_geom` with `st_geomfromtext`, `st_x`, and `st_y` to measure the great-circle distance from that code to every other ZIP code in the table.

From **10001 (New York)**, the nearest neighbor (`10199`) is **0.1 miles** away, the bulk of the country sits within **1,500 miles** with a West Coast shoulder near **2,500 miles**, and the farthest US ZIP code is **96916 (Malesso', Guam)** at **7,960.0 miles**. Switch the dropdown to **67467 (Ada, KS)** or **96815 (Honolulu, HI)** to watch the histogram reshape itself.
*/
;

/* input
name: home_zip
label: Starting ZIP code
type: dropdown
options: [10001 New York NY, 02108 Boston MA, 33139 Miami Beach FL, 60601 Chicago IL, 67467 Ada KS, 78701 Austin TX, 90210 Beverly Hills CA, 98101 Seattle WA, 96815 Honolulu HI, 99723 Utqiagvik AK]
default: 10001 New York NY
*/
;

-- @dist_hist [Distance from the chosen ZIP code to 8,000 sampled US ZIP codes (miles)]
-- histogram { x: "miles", bins: 40, xLabel: "Great-circle distance (miles)" }
WITH pts AS (
  SELECT zip_code,
         st_x(st_geomfromtext(internal_point_geom)) AS lon,
         st_y(st_geomfromtext(internal_point_geom)) AS lat
  FROM google.geo_us_boundaries.zip_codes
), origin AS (
  SELECT lon AS o_lon, lat AS o_lat
  FROM pts
  WHERE zip_code = left({{home_zip}}, 5)
)
SELECT round(7918 * asin(sqrt(
         pow(sin(radians(p.lat - o.o_lat) / 2), 2)
         + cos(radians(o.o_lat)) * cos(radians(p.lat))
         * pow(sin(radians(p.lon - o.o_lon) / 2), 2)))) AS miles
FROM pts p CROSS JOIN origin o
WHERE p.zip_code <> left({{home_zip}}, 5)
USING SAMPLE reservoir(8000 ROWS) REPEATABLE (7);

-- @dist_extremes [Five nearest and five farthest ZIP codes from the chosen ZIP]
WITH pts AS (
  SELECT zip_code, coalesce(city, '(no city)') AS place, state_code,
         st_x(st_geomfromtext(internal_point_geom)) AS lon,
         st_y(st_geomfromtext(internal_point_geom)) AS lat
  FROM google.geo_us_boundaries.zip_codes
), origin AS (
  SELECT lon AS o_lon, lat AS o_lat
  FROM pts
  WHERE zip_code = left({{home_zip}}, 5)
), dists AS (
  SELECT p.zip_code, p.place, p.state_code AS state,
         round(7918 * asin(sqrt(
           pow(sin(radians(p.lat - o.o_lat) / 2), 2)
           + cos(radians(o.o_lat)) * cos(radians(p.lat))
           * pow(sin(radians(p.lon - o.o_lon) / 2), 2))), 1) AS miles
  FROM pts p CROSS JOIN origin o
  WHERE p.zip_code <> left({{home_zip}}, 5)
)
SELECT zip_code, place, state, miles
FROM dists
QUALIFY row_number() OVER (ORDER BY miles ASC) <= 5
  OR row_number() OVER (ORDER BY miles DESC) <= 5
ORDER BY miles ASC;

/* md
**Try next:** switch the starting ZIP code to `96815 Honolulu HI` or `99723 Utqiagvik AK`, or filter the scatter map to a single state such as `WHERE state_code = 'AK'`.

Data: [U.S. Census Bureau TIGER/Line](https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html) ZIP Code Tabulation Areas, published as a public Iceberg table by Google.
*/
;
