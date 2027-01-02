/* md
# Famous for an hour

Five public tables in the `wikipedia` schema log hourly English Wikipedia pageviews from May 2015 to July 2021. Their names promise five neat groups: bands, composers, singers, writers, and activists.

Open them, and the first surprise is not a spike at all. It is how wildly lopsided the five tables are, and what is actually hiding inside the small ones.

Run a cell with *Ctrl* or *Cmd* and *Enter*, or press **App** at the top to view the charts without the SQL.
*/
;

-- @inventory [Rows in each Wikipedia table, May 2015 to July 2021]
-- metric { x: "table", y: "rows" }
SELECT 'Bands' AS "table", count(*) AS rows FROM google.wikipedia.table_bands
UNION ALL
SELECT 'Composers', count(*) FROM google.wikipedia.table_composers
UNION ALL
SELECT 'Writers', count(*) FROM google.wikipedia.table_writers
UNION ALL
SELECT 'Singers', count(*) FROM google.wikipedia.table_singers
UNION ALL
SELECT 'Activists', count(*) FROM google.wikipedia.table_activists;

/* md
## 1. What is really in the five tables

`table_bands` holds **560,460,538 rows**, spanning over six years of hourly pageviews across tens of thousands of band articles. The other four tables combined hold only **171,929 rows across 14 articles**: four in composers, four in singers, three in writers, and three in activists.

Worse, most of those 14 titles do not match their table name. `table_composers` gets **96% of its views** from the rock band `Escape the Fate` (687,223 views across 54,575 hours), plus the electronic band `Single Gun Theory`, and both appear with identical counts in `table_bands` (191 and 4 views on July 1, 2021). `table_writers` has no writers at all: it holds `Author citation (botany)`, `Michigan Department of Education`, and `Constituent Assembly of Mexico City`.
*/
;

-- @small_titles [All 14 titles in the four small tables, with July 1, 2021 overlap in table_bands]
WITH small AS (
  SELECT 'composers' AS grp, title, datehour, views FROM google.wikipedia.table_composers
  UNION ALL
  SELECT 'singers', title, datehour, views FROM google.wikipedia.table_singers
  UNION ALL
  SELECT 'writers', title, datehour, views FROM google.wikipedia.table_writers
  UNION ALL
  SELECT 'activists', title, datehour, views FROM google.wikipedia.table_activists
), bands_day AS (
  SELECT title, sum(views) AS views_jul1
  FROM google.wikipedia.table_bands
  WHERE datehour >= '2021-07-01 00:00:00+00' AND datehour < '2021-07-02 00:00:00+00'
  GROUP BY title
)
SELECT s.grp AS "table", replace(s.title, '_', ' ') AS title,
       count(*) AS hours, sum(s.views) AS views,
       max(s.views) AS "peak hour", arg_max(s.datehour, s.views)::date AS "peak day",
       sum(s.views) FILTER (s.datehour >= '2021-07-01' AND s.datehour < '2021-07-02')
         AS "Jul 1 views",
       b.views_jul1 AS "in bands Jul 1"
FROM small s
LEFT JOIN bands_day b USING (title)
GROUP BY s.grp, s.title, b.views_jul1
ORDER BY s.grp, views DESC;

/* md
Only hours with at least one view are stored, so quiet pages have gaps while popular ones appear in almost every hour of the six-year span.

## 2. The long tail of 31,114 bands

`table_bands` really is bands, and on a single ordinary day (July 1, 2021) readers visited **31,114 distinct band pages** for 939,964 total views. Attention is sharply skewed. **More than half of all bands (53.6%, or 16,677 titles) got five views or fewer** all day, taking just 4.2% of traffic, while the 294 bands with 500+ views (0.9% of titles) took 31.3% of every pageview.
*/
;

-- @long_tail [Share of titles vs share of views by daily volume, July 1, 2021]
-- bar { x: "bucket", y: ["share of titles %", "share of views %"], sort: "none", stacked: false }
WITH daily AS (
  SELECT title, sum(views) AS views
  FROM google.wikipedia.table_bands
  WHERE datehour >= '2021-07-01 00:00:00+00' AND datehour < '2021-07-02 00:00:00+00'
  GROUP BY title
), buckets AS (
  SELECT CASE
           WHEN views = 1 THEN '1 view'
           WHEN views <= 5 THEN '2 to 5'
           WHEN views <= 20 THEN '6 to 20'
           WHEN views <= 100 THEN '21 to 100'
           WHEN views <= 500 THEN '101 to 500'
           ELSE '500+'
         END AS bucket,
         min(views) AS ord, count(*) AS titles, sum(views) AS views
  FROM daily
  GROUP BY bucket
)
SELECT bucket, titles, views,
       round(100.0 * titles / sum(titles) OVER (), 1) AS "share of titles %",
       round(100.0 * views / sum(views) OVER (), 1) AS "share of views %"
FROM buckets
ORDER BY ord;

/* md
## 3. Eurovision night: Måneskin goes vertical

Most days The Beatles, Queen, and Pink Floyd sit calmly at the top of `table_bands`. Live television breaks that order in minutes. On the night of May 22, 2021, the Italian rock band **Måneskin** won the Eurovision Song Contest final, and their Wikipedia page jumped from about 400 views an hour to **20,099 views at 00:00 UTC on May 23**.

Notice the second wave after sunrise: traffic fell to 1,478 views at 05:00 UTC while Europe slept, then climbed back to 4,958 at 08:00 UTC as people woke up to the news.
*/
;

-- @eurovision [Hourly views for Måneskin around the Eurovision 2021 final, UTC]
-- line { x: "hour", y: "views" }
SELECT datehour AS hour, views
FROM google.wikipedia.table_bands
WHERE title = 'Måneskin'
  AND datehour >= '2021-05-21 12:00:00+00' AND datehour < '2021-05-25 12:00:00+00'
ORDER BY hour;

/* md
Zoom out to the full week of the contest and compare the six most-read bands. All week long The Beatles and Queen stayed near 3,300 to 6,800 views a day. On May 23, **Måneskin hit 130,086 views in a single day**, twenty-eight times The Beatles, while fellow finalists Go A (Ukraine) and Hooverphonic (Belgium) surged alongside them.
*/
;

-- @eurovision_race [Daily views of the top six bands during Eurovision week, May 18 to 26, 2021]
-- area { x: "day", y: "views", color: "band", stacked: false }
WITH daily AS (
  SELECT datehour::date AS day,
         replace(replace(title, '_', ' '), ' (band)', '') AS band,
         sum(views) AS views
  FROM google.wikipedia.table_bands
  WHERE datehour >= '2021-05-18 00:00:00+00' AND datehour < '2021-05-27 00:00:00+00'
  GROUP BY ALL
), top6 AS (
  SELECT band FROM daily GROUP BY band ORDER BY sum(views) DESC LIMIT 6
)
SELECT day, band, views
FROM daily
JOIN top6 USING (band)
ORDER BY day, views DESC;

/* md
## 4. A Super Bowl halftime spike

An even sharper one-hour peak happened on February 7 and 8, 2016, during the **Super Bowl 50 halftime show**. **Coldplay drew 105,386 views in 26 hours**, peaking at 41,669 views at 02:00 UTC. **Destiny's Child** peaked in that exact same hour (812 views, 7,236 in total, fifth overall): Beyoncé was on the field too.
*/
;

-- @superbowl [Most-read bands during Super Bowl 50, Feb 7 22:00 to Feb 9 00:00 UTC, 2016]
-- bar { x: "band", y: "views", sort: "none", labels: "views" }
SELECT replace(replace(title, '_', ' '), ' (band)', '') AS band,
       sum(views) AS views, max(views) AS "peak hour",
       arg_max(datehour, views) AS "peak at"
FROM google.wikipedia.table_bands
WHERE datehour >= '2016-02-07 22:00:00+00' AND datehour < '2016-02-09 00:00:00+00'
GROUP BY title
ORDER BY views DESC
LIMIT 10;

/* md
## 5. Catching an unexplained spike

Some spikes have no obvious televised event in the table, and a control chart finds them automatically. In `table_singers`, **Bani Thani** normally gets 15 to 39 views a day. On **July 24 and 25, 2020**, it suddenly jumped to **3,797 views on the 24th and 2,865 on the 25th** (6,662 views in two days, more than a tenth of its 53,214 six-year total) before dropping right back to 38 on July 26.
*/
;

-- @bani_control [Daily views of Bani Thani in July 2020, control limits at 3 sigma]
-- control { x: "day", y: "views" }
SELECT datehour::date AS day, sum(views) AS views
FROM google.wikipedia.table_singers
WHERE title = 'Bani_Thani'
  AND datehour >= '2020-07-01 00:00:00+00' AND datehour < '2020-08-01 00:00:00+00'
GROUP BY ALL
ORDER BY day;

/* md
## 6. The readers' clock

English Wikipedia runs on UTC in these tables, so the busiest hours reveal where the readers live. Across a clean week in `table_bands` (June 14 to 20, 2021), traffic dips to its floor at **06:00 to 08:00 UTC** (171,590 views at 07:00 UTC) and rises to a broad plateau from **15:00 to 21:00 UTC** (peaking at 315,821 views at 20:00 UTC), when Europe's evening overlaps North America's afternoon.
*/
;

-- @band_week [Band pageviews by weekday and UTC hour, June 14 to 20, 2021]
-- heatmap { x: "hour", y: "weekday", value: "views" }
SELECT hour(datehour) AS hour, isodow(datehour) || ' ' || dayname(datehour) AS weekday,
       sum(views) AS views
FROM google.wikipedia.table_bands
WHERE datehour >= '2021-06-14 00:00:00+00' AND datehour < '2021-06-21 00:00:00+00'
GROUP BY ALL
ORDER BY weekday, hour;

-- @band_clock [Total band pageviews by UTC hour around the clock, June 14 to 20, 2021]
-- radial { x: "hour", y: "views" }
SELECT hour(datehour) AS hour, sum(views) AS views
FROM google.wikipedia.table_bands
WHERE datehour >= '2021-06-14 00:00:00+00' AND datehour < '2021-06-21 00:00:00+00'
GROUP BY ALL
ORDER BY hour;

/* md
Split the four small tables by their flagship article and the clock separates the continents. **Bani Thani's everyday reading peaks at 07:00 UTC (5.96%)**, midday in India and right when `table_bands` is quietest, plus a lone bump at 23:00 UTC (5.98%) left by that July 2020 spike. **Escape the Fate peaks at 20:00 UTC (5.43%)** in the American afternoon, while `Author citation` (5.03%) and `WHO Ambassador` (5.75%) both peak at **16:00 UTC**.
*/
;

-- @article_clocks [Share of hourly views by UTC hour for four small-table articles, %]
-- line { x: "hour", y: "percent", color: "article", xLabel: "UTC hour" }
WITH four AS (
  SELECT 'Escape the Fate' AS article, datehour, views
  FROM google.wikipedia.table_composers
  WHERE title = 'Escape_the_Fate'
  UNION ALL
  SELECT 'Bani Thani', datehour, views
  FROM google.wikipedia.table_singers
  WHERE title = 'Bani_Thani'
  UNION ALL
  SELECT 'Author citation', datehour, views
  FROM google.wikipedia.table_writers
  WHERE title = 'Author_citation_(botany)'
  UNION ALL
  SELECT 'WHO Ambassador', datehour, views
  FROM google.wikipedia.table_activists
  WHERE title = 'WHO_Goodwill_Ambassador'
)
SELECT article, hour(datehour) AS hour,
       round(100.0 * sum(views) / sum(sum(views)) OVER (PARTITION BY article), 2) AS percent
FROM four
GROUP BY ALL
ORDER BY article, hour;

/* md
## 7. Inspect any small-table article

Pick one of the main articles from `composers`, `singers`, `writers`, or `activists` to inspect its daily 2020 calendar and its six sharpest hourly spikes across all six years. For `Bani_Thani`, the 22:00 UTC hour on July 24, 2020 jumped to **1,260 views against a 2.2-view rolling average (572.7x)** before hitting 2,497 the next hour.
*/
;

/* input
name: article
label: Small-table article
type: dropdown
options: [Bani_Thani, Escape_the_Fate, Author_citation_(botany), Single_Gun_Theory, Michigan_Department_of_Education, Kurzwellen, WHO_Goodwill_Ambassador, Information_activism, WEGZ]
default: Bani_Thani
*/
;

-- @article_calendar [Daily views of the selected article across 2020]
-- calendar-heatmap { x: "day", y: "views", weekStart: "monday" }
WITH all_small AS (
  SELECT title, datehour, views FROM google.wikipedia.table_composers
  UNION ALL
  SELECT title, datehour, views FROM google.wikipedia.table_singers
  UNION ALL
  SELECT title, datehour, views FROM google.wikipedia.table_writers
  UNION ALL
  SELECT title, datehour, views FROM google.wikipedia.table_activists
)
SELECT datehour::date AS day, sum(views) AS views
FROM all_small
WHERE title = {{article}}
  AND datehour >= '2020-01-01 00:00:00+00' AND datehour < '2021-01-01 00:00:00+00'
GROUP BY ALL
ORDER BY day;

-- @article_peaks [Top six peak hours of the selected article against its 24-hour rolling baseline]
WITH all_small AS (
  SELECT title, datehour, views FROM google.wikipedia.table_composers
  UNION ALL
  SELECT title, datehour, views FROM google.wikipedia.table_singers
  UNION ALL
  SELECT title, datehour, views FROM google.wikipedia.table_writers
  UNION ALL
  SELECT title, datehour, views FROM google.wikipedia.table_activists
), scored AS (
  SELECT datehour AS "UTC hour", views,
         round(avg(views) OVER (
           ORDER BY datehour ROWS BETWEEN 24 PRECEDING AND 1 PRECEDING
         ), 1) AS "prior 24h avg"
  FROM all_small
  WHERE title = {{article}}
)
SELECT "UTC hour", views, "prior 24h avg",
       round(views / nullif("prior 24h avg", 0), 1) AS "multiple"
FROM scored
ORDER BY views DESC
LIMIT 6;

/* md
**Try next:** switch the dropdown above to `Escape_the_Fate` or `WEGZ`, or change the date window in `@superbowl` to another major music weekend between May 2015 and July 2021 (keep the `datehour` filter narrow so `table_bands` skips unneeded files).

Data: Wikimedia hourly pageviews (May 2015 to July 2021), published as five public Iceberg tables in `google.wikipedia`.
*/
;
