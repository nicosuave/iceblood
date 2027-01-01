/* md
# Mapping the planet

OpenStreetMap is a single map of the world drawn by volunteers and public imports: every road, building, bench, river and border. This Iceberg table holds a snapshot of the whole planet from November 8, 2021: **993,320,998 features** stored in **2,801 Parquet files**, 90.25 GB in all.

Scanning all 90 GB takes too long for an interactive notebook. Instead, the queries below combine three tricks: reading Iceberg file metadata directly (`.files`), filtering on extreme bounds so the engine skips about 99% of the files, and taking a fast contiguous slice of Northern California when we look at distributions and tags.

Run a cell with *Ctrl* or *Cmd* and *Enter*, edit any query, or press **App** at the top to see the charts without the SQL.
*/
;

-- @overview [The whole planet table in four numbers, from Iceberg metadata]
-- metric { y: ["features", "files", "gigabytes", "max edits"] }
SELECT sum(record_count) AS features,
       count(*) AS files,
       round(sum(file_size_in_bytes) / 1e9, 1) AS gigabytes,
       max(readable_metrics.osm_version.upper_bound) AS "max edits"
FROM google.geo_openstreetmap.planet_features.files;

/* md
## 1. The most edited places on Earth

Every feature carries an `osm_version` counter that increments each time someone edits it. Because Iceberg manifests record the highest `osm_version` inside each file, filtering for `osm_version >= 1800` **leaves 15 of the 2,801 files to read** and searches nearly a billion rows in about a second. Every spot in the top twelve is European: long-distance highways, cycle routes, hiking networks and one country, led by Germany's **Bundesstrasse 7 at 2,703 versions**.
*/
;

-- @most_edited [Twelve most edited named features on OpenStreetMap, versions]
-- bar { x: "feature", y: "versions", sort: "none", labels: "versions" }
SELECT CASE osm_id
         WHEN 21510 THEN 'Bundesstrasse 7'
         WHEN 4462028 THEN 'Wandelnetwerk Fryslan'
         WHEN 26946 THEN 'European route E 85'
         WHEN 9579 THEN 'UK Cycle Route 1'
         WHEN 33702 THEN 'European route E 28'
         WHEN 62781 THEN 'Germany (land mass)'
         WHEN 9744965 THEN 'Wandelnetwerk Groningen'
         WHEN 22679 THEN 'Bundesstrasse 51'
         WHEN 7277 THEN 'Main-Radweg'
         WHEN 31584 THEN 'B 4 ohne Bayern'
         WHEN 158359 THEN 'Margueritruten'
         WHEN 29891 THEN 'Bundesstrasse 9'
         ELSE coalesce(all_tags['name:en'], all_tags['name'])
       END AS feature,
       osm_version AS versions
FROM google.geo_openstreetmap.planet_features
WHERE osm_version >= 1800
  AND coalesce(all_tags['name:en'], all_tags['name']) IS NOT NULL
ORDER BY osm_version DESC
LIMIT 12;

/* md
One surprise takes third place if you drop the name filter: an unnamed dirt road in Cameroon (`lines`, `osm_id = 885527284`, tagged only `highway=unclassified` and `surface=ground`) was edited **2,481 times**. Even after 2,478 versions, European route E 85 still carries a `fixme` tag noting its ordering in Lithuania.

## 2. Fossils untouched since 2006

The same manifest pruning works at the opposite end of time. The oldest surviving objects in the table are unlabeled points tagged `{created_by=JOSM}` near Dresden, Germany from **January 22, 2006**, untouched for nearly sixteen years. Filter for features that carry a `name` before April 2006 and the oldest untouched relics are side streets in **southeast London, Wisconsin and Sutton Coldfield, England**, all still at version 1.
*/
;

-- @oldest_named [Oldest untouched named features on OpenStreetMap, March 2006]
SELECT feature_type AS type, osm_id, osm_version AS ver,
       osm_timestamp::date AS "untouched since",
       all_tags['name'] AS name,
       coalesce(all_tags['highway'], 'untagged') AS kind
FROM google.geo_openstreetmap.planet_features
WHERE osm_timestamp < '2006-04-01'
  AND all_tags['name'] IS NOT NULL
ORDER BY osm_timestamp ASC
LIMIT 15;

/* md
## 3. One million features in Northern California

Each file holds features that lie close together on Earth. To inspect edit history, daily rhythms and tags in a couple of seconds, the next cells read a **contiguous slice of the first 1 million rows**, which covers the San Francisco Bay Area and Northern California. Because this is a regional slice rather than a planetary sample, its patterns reflect California's mix of local mappers and public imports.

Even in this one region, **multipolygons lead the map at 38%** (379,971 features, mostly building footprints), ahead of lines (347,478) and points (264,674).
*/
;

-- @feature_types [Share of feature types, 1M Northern California slice]
-- donut { x: "type", y: "features" }
SELECT feature_type AS type, count(*) AS features
FROM (
  SELECT feature_type
  FROM google.geo_openstreetmap.planet_features
  LIMIT 1000000
)
GROUP BY ALL
ORDER BY features DESC;

/* md
Plot when each of those 1 million features was last touched and the history of the map reads like tree rings. The small spike of lines in **October 2007** looks like the import of US Census roads (TIGER): 8,109 of them have never been touched since. The tall towers after 2017 are bulk edits, tens of thousands of features at a time, on top of steady day-to-day mapping.
*/
;

-- @by_month [Last edit by month and type, 1M Northern California slice]
-- area { x: "month", y: "features", color: "type" }
SELECT date_trunc('month', osm_timestamp)::date AS month,
       feature_type AS type, count(*) AS features
FROM (
  SELECT osm_timestamp, feature_type
  FROM google.geo_openstreetmap.planet_features
  LIMIT 1000000
)
WHERE feature_type IN ('multipolygons', 'lines', 'points')
GROUP BY ALL
ORDER BY month, type;

/* md
## 4. One hour, 61,357 edits

Count last edits by weekday and UTC hour and you might conclude that California maps on Thursday nights. It does not. The darkest square is a single hour: **61,357 of the million features were last touched on February 11, 2021 between 06:00 and 07:00 UTC**, about 17 a second, so it looks like a bulk upload. Two more bulk days, July 9 and September 18, 2020, explain the other dark squares. On a typical day only about 50 of these features got their last edit, weekday or weekend.
*/
;

-- @mapper_clock [Last edits by weekday and UTC hour, 1M Northern California slice]
-- heatmap { x: "hour", y: "weekday", value: "features" }
SELECT hour(osm_timestamp) AS hour,
       isodow(osm_timestamp) || ' ' || dayname(osm_timestamp) AS weekday,
       count(*) AS features
FROM (
  SELECT osm_timestamp
  FROM google.geo_openstreetmap.planet_features
  LIMIT 1000000
)
GROUP BY ALL
ORDER BY weekday, hour;

/* md
## 5. Almost everything is edited once

Put `osm_version` into buckets on a logarithmic axis and the heavy tail appears cleanly. **More than 60% of all features (605,294 of 1 million) sit at version 1**, never edited after creation, while only 168 in the entire million-row slice have been edited more than 50 times.
*/
;

-- @versions [Features by edit count (log scale), 1M Northern California slice]
-- bar { x: "versions", y: "features", sort: "none", yScale: "log" }
SELECT CASE
         WHEN osm_version = 1 THEN '1'
         WHEN osm_version = 2 THEN '2'
         WHEN osm_version BETWEEN 3 AND 5 THEN '3 to 5'
         WHEN osm_version BETWEEN 6 AND 10 THEN '6 to 10'
         WHEN osm_version BETWEEN 11 AND 25 THEN '11 to 25'
         WHEN osm_version BETWEEN 26 AND 50 THEN '26 to 50'
         ELSE '51+'
       END AS versions,
       count(*) AS features
FROM (
  SELECT osm_version
  FROM google.geo_openstreetmap.planet_features
  LIMIT 1000000
)
GROUP BY ALL
ORDER BY min(osm_version);

/* md
## 6. IDs as a geological clock

OpenStreetMap issues `osm_id` sequentially in separate counters for nodes (`points`) and ways (`lines`). A version-1 feature still carries the date it was created, so take only those and the median ID climbs smoothly every year: **nodes grow from roughly 125 million in 2007 to 8.4 billion in 2021**, while ways climb from 10 million to 950 million. Even without a timestamp, an object's ID tells you roughly which year it was drawn.
*/
;

-- @id_clock [Median ID of version-1 features by year in millions, 1M slice]
-- line { x: "year", y: "median ID (M)", color: "type", yScale: "log" }
SELECT date_trunc('year', osm_timestamp)::date AS year,
       feature_type AS type,
       round(median(osm_id) / 1e6, 1) AS "median ID (M)"
FROM (
  SELECT osm_timestamp, feature_type, osm_id, osm_version
  FROM google.geo_openstreetmap.planet_features
  LIMIT 1000000
)
WHERE feature_type IN ('points', 'lines')
  AND osm_version = 1 AND osm_id IS NOT NULL
GROUP BY ALL
ORDER BY type, year;

/* md
## 7. Inside the tags

The `all_tags` column is a `MAP(VARCHAR, VARCHAR)` holding everything mappers choose to describe, from building heights to whether a park bench has a backrest. Reading `all_tags` over a **350,000-row Bay Area slice** (one Parquet file) keeps each query around a second. Filtering `map_keys(all_tags)` with a lambda highlights San Francisco's multilingual streetscape, from the **Wikimedia Foundation in 7 languages** to banks, restaurants and a karaoke bar with Chinese or Japanese names.
*/
;

-- @multilingual [Most translated places in a 350,000-row Bay Area slice]
WITH named AS (
  SELECT all_tags
  FROM (
    SELECT all_tags
    FROM google.geo_openstreetmap.planet_features
    LIMIT 350000
  )
  WHERE all_tags['name'] IS NOT NULL
    AND (all_tags['name:zh'] IS NOT NULL OR all_tags['name:es'] IS NOT NULL
      OR all_tags['name:ja'] IS NOT NULL OR all_tags['name:fr'] IS NOT NULL)
)
SELECT all_tags['name'] AS name,
       coalesce(all_tags['place'], all_tags['tourism'],
                all_tags['boundary'], all_tags['amenity']) AS kind,
       len(list_filter(map_keys(all_tags),
           lambda k: k LIKE 'name:%'
             AND k NOT LIKE 'name:etymology%')) AS languages,
       all_tags['name:zh'] AS chinese,
       all_tags['name:ja'] AS japanese,
       all_tags['name:es'] AS spanish
FROM named
ORDER BY languages DESC, name, kind
LIMIT 10;

/* md
Pick a tag key below to count its twelve most common values in the same 350,000-row slice. Under **amenity**, **restaurants (1,867) lead parking (1,759), 1,599 benches and 670 cafes**. Switch to **cuisine**, **highway**, **shop**, **leisure**, **natural** or **tourism** to see what else mappers record.
*/
;

/* input
name: tag_key
label: Tag key
type: dropdown
options: [amenity, cuisine, highway, shop, leisure, natural, tourism]
default: amenity
*/
;

-- @tag_explorer [Top twelve values of the chosen tag key, 350k Bay Area slice]
-- bar { x: "value", y: "features", sort: "none", labels: "features" }
SELECT all_tags[{{tag_key}}] AS value, count(*) AS features
FROM (
  SELECT all_tags
  FROM google.geo_openstreetmap.planet_features
  LIMIT 350000
)
WHERE all_tags[{{tag_key}}] IS NOT NULL
GROUP BY ALL
ORDER BY features DESC
LIMIT 12;

/* md
**Try next:** switch the tag dropdown to `cuisine` or `natural`, query `WHERE osm_id < 100` to see some of the very first streets, many of them in Sutton Coldfield, or inspect `all_tags['opening_hours']` on the 350k slice to find how many places stay open `24/7`.

Data: [OpenStreetMap](https://www.openstreetmap.org/copyright) planet features snapshot (November 2021), published as a public Iceberg table by Google.
*/
;
