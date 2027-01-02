/* md
# What America googled

Every day from August 2 to September 3, 2026, Google logged the 25 top trending US search terms and attached five years of weekly scores across **210 market areas**. That makes **45.3 million rows** describing just **808 distinct terms**, read live from Google's public Iceberg table.

Run a cell with *Ctrl* or *Cmd* and *Enter*, edit any query, or click **App** at the top to explore the charts and switch terms with the dropdown.
*/
;

-- @totals [Thirty-three days of trends and five years of history]
-- metric { y: ["rows", "distinct terms", "days", "market areas"] }
SELECT count(*) AS rows,
       count(DISTINCT term) AS "distinct terms",
       count(DISTINCT refresh_date) AS days,
       count(DISTINCT dma_id) AS "market areas"
FROM google.google_trends.top_terms;

/* md
## 1. Thirty-three days of late summer

Because every term is repeated across 210 market areas and 261 or 262 weeks, counting daily appearances requires `DISTINCT`. Grouping the 825 daily slots by keyword shows **sports as the largest recognizable theme** as NFL preseason, WNBA games, and European soccer kick off, alongside recurring waves of weather alerts, food recalls, film and TV news, and video games.
*/
;

-- @daily_themes [Daily top-25 terms by theme, August 2 to September 3, 2026]
-- area { x: "day", y: "terms", color: "theme" }
WITH daily AS (
  SELECT DISTINCT refresh_date AS day, term
  FROM google.google_trends.top_terms
)
SELECT day,
       CASE
         WHEN regexp_matches(term,
           'storm|tornado|hurricane|quake|weather|snow|flood|el nino|forecast')
           AND NOT regexp_matches(term, '\bvs\b|snow stock|weatherly')
           THEN 'Weather'
         WHEN regexp_matches(term,
           '\bvs\b|game|nfl|mlb|nba|wnba|ncaa|ufc|pga|liga|world series|preseason|'
           || 'football|baseball|soccer|tennis|golf|quarterback|bears|cowboys|'
           || 'packers|rams|49ers|bills|vikings|browns|bengals|falcons|cubs|'
           || 'clippers|arsenal|barcelona|madrid|messi|gauff|kelce|donald')
           THEN 'Sports'
         WHEN regexp_matches(term,
           'recall|lettuce|food|m&m|coffee|dunkin|chipotle|happy meal|sugar|diet|'
           || 'ice cream|mango|blueberry|berry|egg|mountain dew|restaurant')
           THEN 'Food & recalls'
         WHEN regexp_matches(term,
           'movie|film|season|cast|episode|netflix|disney|marvel|star wars|'
           || 'walking dead|survivor|ncis|concert|lineup|singer|taylor swift|'
           || 'dolly parton|frozen|wolverine|dancing with the stars')
           THEN 'Film, TV & music'
         WHEN regexp_matches(term,
           'gta|grand theft|fortnite|software|galaxy|outage|verizon|spacex|stock|'
           || 'bitcoin|walmart|walgreens|dyson|tap to pay|flight')
           THEN 'Games, tech & business'
         ELSE 'Other news'
       END AS theme,
       count(*) AS terms
FROM daily
GROUP BY ALL
ORDER BY day, theme;

/* md
Most terms make the top 25 on a single day and vanish. Only **16 of 808 terms returned on a second or third day**, led by `severe thunderstorm watch` on three separate dates. Filtering to weather, sports, food, games, and tech highlights the recurring stories of the month.
*/
;

-- @returning_terms [Weather, sports, food, games and tech terms appearing on multiple days]
SELECT term,
       count(DISTINCT refresh_date) AS days,
       list_sort(list(DISTINCT refresh_date)) AS dates,
       min(rank) AS "best rank",
       round(100.0 * count(score) FILTER (week < '2026-07-01')
         / count(*) FILTER (week < '2026-07-01'), 1) AS "% weeks before July"
FROM google.google_trends.top_terms
WHERE term IN (
  'severe thunderstorm watch', 'aaron donald', 'la liga', 'tornado watch',
  'verizon outage', 'food recalls', 'nfl games today', 'coco gauff',
  'grand theft auto vi', 'rams'
)
GROUP BY ALL
ORDER BY days DESC, "best rank" ASC;

/* md
## 2. Flash in the pan vs evergreen

Each term carries five years of weekly scores back to August 2021. Measuring the share of market-area weeks that had a score before July 2026 reveals a stark split: **two thirds of trending terms (531 of 808) scored in under 1% of prior market-weeks**, while a small evergreen core such as `football`, `snow`, `sugar`, `diet`, and `national park` appears almost every week. Notice a quirk of the data: even brand-new August 2026 searches like `hello kitty godzilla happy meal` still carry sparse scores in 0.26% of earlier market-weeks, so the floor never hits zero.
*/
;

-- @evergreen_ecdf [Share of 808 terms by % of market-area weeks scored before July 2026]
-- ecdf { x: "percent scored before July", xLabel: "% of market-weeks scored (2021-2026)" }
SELECT term,
       round(100.0 * count(score) / count(*), 2) AS "percent scored before July"
FROM google.google_trends.top_terms
WHERE week < '2026-07-01'
GROUP BY ALL
ORDER BY "percent scored before July";

/* md
## 3. Five years of American seasons

Take six evergreen terms and plot the week of the year whenever a market area scores 50 or higher. **The entire calendar writes itself across one ridgeline**: `diet` stays level all year, `snow` splits across deep winter and December, `tornado warning` rises in spring, `national park` crests in summer, `little league world series` spikes sharply in August, and `football` takes over every autumn.
*/
;

-- @seasons_ridgeline [Week of the year when six seasonal terms score 50+, up to 1,000 rows each]
-- ridgeline { x: "week of year", color: "term", xLabel: "Week of the year (1 to 52)" }
SELECT term, weekofyear(week) AS "week of year"
FROM google.google_trends.top_terms
WHERE term IN (
  'diet', 'snow', 'tornado warning', 'national park',
  'little league world series', 'football'
)
  AND score >= 50
QUALIFY row_number() OVER (PARTITION BY term ORDER BY hash(term, week, dma_id)) <= 1000;

/* md
Zoom in on `football` across all five years. Every late August and September (around weeks 34 to 36) the grid turns solid across the country, stays dark through December, and **switches off right after the Super Bowl in mid-February** (weeks 6 to 7).
*/
;

-- @football_calendar [Weekly US average score for "football" by year and week of year]
-- heatmap { x: "week of year", y: "year", value: "avg score" }
SELECT lpad(weekofyear(week)::varchar, 2, '0') AS "week of year",
       year(week)::varchar AS year,
       round(avg(coalesce(score, 0)), 1) AS "avg score"
FROM google.google_trends.top_terms
WHERE term = 'football'
GROUP BY ALL
ORDER BY year, "week of year";

/* md
## 4. The Honolulu snow paradox

If you average the five-year score of `snow` by market area, **Honolulu (43.7), Las Vegas (37.5), and Phoenix (32.7) finish far ahead of Buffalo (7.5) and Minneapolis (16.0)**. That is not a data bug, it is how Google Trends scales each area independently from 0 to 100: a single massive blizzard in Buffalo hits 100 and compresses all other 261 weeks to a median of 4, while Honolulu has no blizzard spike to crush its steady year-round baseline.
*/
;

-- @snow_paradox [Five-year weekly score for "snow" in four cities, scaled 0-100 per city]
-- line { x: "week", y: "score", color: "city" }
SELECT week,
       CASE dma_name
         WHEN 'Honolulu HI' THEN 'Honolulu'
         WHEN 'Buffalo NY' THEN 'Buffalo'
         WHEN 'Minneapolis-St. Paul MN' THEN 'Minneapolis'
         WHEN 'Dallas-Ft. Worth TX' THEN 'Dallas'
       END AS city,
       coalesce(score, 0) AS score
FROM google.google_trends.top_terms
WHERE term = 'snow'
  AND dma_name IN (
    'Honolulu HI', 'Buffalo NY', 'Minneapolis-St. Paul MN', 'Dallas-Ft. Worth TX'
  )
ORDER BY week, city;

/* md
## 5. Where America searches for storms and home teams

Storm alerts draw a map of the country's severe-weather corridor. Averaging weekly scores across states with at least three market areas puts **Oklahoma at the top for both tornado watches (5.1) and severe thunderstorm watches (6.8)**, followed on combined storm scores by Virginia, Arkansas, Kansas, Alabama, and Missouri.
*/
;

-- @storm_states [Average five-year score for three storm terms, top 10 states]
-- bar { x: "state", y: ["tornado warning", "tornado watch", "thunderstorm watch"], stacked: false, sort: "none" }
SELECT split_part(dma_name, ' ', -1) AS state,
       round(avg(coalesce(score, 0)) FILTER (term = 'tornado warning'), 1)
         AS "tornado warning",
       round(avg(coalesce(score, 0)) FILTER (term = 'tornado watch'), 1)
         AS "tornado watch",
       round(avg(coalesce(score, 0)) FILTER (term = 'severe thunderstorm watch'), 1)
         AS "thunderstorm watch"
FROM google.google_trends.top_terms
WHERE term IN ('tornado warning', 'tornado watch', 'severe thunderstorm watch')
  AND refresh_date IN ('2026-08-11', '2026-08-20', '2026-08-07')
GROUP BY ALL
HAVING count(DISTINCT dma_name) >= 3
ORDER BY "tornado warning" + "tornado watch" + "thunderstorm watch" DESC
LIMIT 10;

/* md
Regional loyalty shows up just as clearly in team and travel searches, with one surprise. `packers` peaks in Green Bay, `buffalo bills` in Buffalo, `49ers` in Northern California, and `national park` in Missoula and Salt Lake City. **`bears` peaks in Anchorage (40.7) and Fairbanks (27.6)**, not Chicago: wildlife searches presumably keep Alaska active all year while football only spikes in autumn.
*/
;

-- @where_most [Top two market areas for six geographic terms, five-year average score]
WITH agg AS (
  SELECT term, dma_name AS "market area",
         round(avg(coalesce(score, 0)), 1) AS "avg score"
  FROM google.google_trends.top_terms
  WHERE term IN ('packers', 'buffalo bills', '49ers', 'cubs', 'national park', 'bears')
  GROUP BY ALL
)
SELECT term, "market area", "avg score"
FROM agg
QUALIFY row_number() OVER (PARTITION BY term ORDER BY "avg score" DESC) <= 2
ORDER BY term, "avg score" DESC;

/* md
## 6. Cities that search alike

Raw weekly scores correlate at roughly 0.9 between any two of these cities because everyone watches football in autumn. Subtracting each week's national average with a window function removes that shared clock and leaves local taste: **New York and Boston (0.62) and Dallas and Houston (0.60) move together**, while Minneapolis and Miami barely overlap (0.13).
*/
;

-- @city_similarity [Correlation of demeaned weekly scores across 10 major cities, 21 terms]
-- correlation { fields: ["New York", "Boston", "Chicago", "Minneapolis", "Dallas", "Houston", "Los Angeles", "Miami", "Seattle", "Denver"] }
WITH clean AS (
  SELECT term, week, dma_name, max(coalesce(score, 0)) AS s
  FROM google.google_trends.top_terms
  WHERE term IN (
    'snow', 'football', 'tornado warning', 'severe thunderstorm watch',
    'national park', 'la liga', 'bears', 'packers', 'dallas cowboys', 'cubs',
    'vikings', '49ers', 'buffalo bills', 'browns', 'bengals', 'falcons',
    'rams', 'messi', 'gta 6', 'diet', 'lettuce'
  )
  GROUP BY ALL
), centered AS (
  SELECT term, week, dma_name,
         s - avg(s) OVER (PARTITION BY term, week) AS rel
  FROM clean
)
SELECT round(max(rel) FILTER (dma_name = 'New York NY'), 1) AS "New York",
       round(max(rel) FILTER (dma_name = 'Boston MA-Manchester NH'), 1) AS "Boston",
       round(max(rel) FILTER (dma_name = 'Chicago IL'), 1) AS "Chicago",
       round(max(rel) FILTER (dma_name = 'Minneapolis-St. Paul MN'), 1) AS "Minneapolis",
       round(max(rel) FILTER (dma_name = 'Dallas-Ft. Worth TX'), 1) AS "Dallas",
       round(max(rel) FILTER (dma_name = 'Houston TX'), 1) AS "Houston",
       round(max(rel) FILTER (dma_name = 'Los Angeles CA'), 1) AS "Los Angeles",
       round(max(rel) FILTER (dma_name = 'Miami-Ft. Lauderdale FL'), 1) AS "Miami",
       round(max(rel) FILTER (dma_name = 'Seattle-Tacoma WA'), 1) AS "Seattle",
       round(max(rel) FILTER (dma_name = 'Denver CO'), 1) AS "Denver"
FROM centered
WHERE dma_name IN (
  'New York NY', 'Boston MA-Manchester NH', 'Chicago IL',
  'Minneapolis-St. Paul MN', 'Dallas-Ft. Worth TX', 'Houston TX',
  'Los Angeles CA', 'Miami-Ft. Lauderdale FL', 'Seattle-Tacoma WA', 'Denver CO'
)
GROUP BY term, week;

/* md
## 7. Pick a search term

Choose any term below to trace its five-year US weekly curve and see the ten market areas with its highest average score.
*/
;

/* input
name: term
label: Search term
type: dropdown
options: [football, snow, tornado warning, severe thunderstorm watch, national park, la liga, gta 6, little league world series, food recalls, lettuce, m&m mint, disney frozen 3]
default: national park
*/
;

-- @term_timeline [Five-year US average weekly score for the selected term]
-- area { x: "week", y: "average score" }
SELECT week,
       round(avg(coalesce(score, 0)), 1) AS "average score"
FROM (
  SELECT week, dma_id, max(score) AS score
  FROM google.google_trends.top_terms
  WHERE term = {{term}}
  GROUP BY ALL
)
GROUP BY ALL
ORDER BY week;

-- @term_top_dmas [Top 10 market areas for the selected term, five-year average score]
-- bar { x: "market area", y: "average score", sort: "none" }
SELECT split_part(dma_name, '-', 1) AS "market area",
       round(avg(coalesce(score, 0)), 1) AS "average score"
FROM (
  SELECT week, dma_name, max(score) AS score
  FROM google.google_trends.top_terms
  WHERE term = {{term}}
  GROUP BY ALL
)
GROUP BY ALL
ORDER BY "average score" DESC
LIMIT 10;

/* md
**Try next:** switch the dropdown to `little league world series`, `gta 6`, or `m&m mint` to see an annual spike, a multi-year buildup, and a one-week viral flash, or add your own city to the correlation matrix.

Data: [Google Trends Top Terms](https://console.cloud.google.com/marketplace/product/bigquery-public-datasets/google-trends-datasets), published as an Iceberg table by Google.
*/
;
