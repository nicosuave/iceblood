/* md
# A century of television

The Internet Movie Database is mostly not movies. Out of **12.75 million rows** in `title_basics`, **9.86 million are TV episodes**, sitting alongside 304,318 series, 72,453 mini-series, 155,851 TV movies, 59,368 specials, and nearly 50,000 video games.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @totals [Television and video games in IMDb, in four numbers]
-- metric { y: ["episodes", "series", "mini-series", "video games"] }
SELECT count(*) FILTER (title_type = 'tvEpisode') AS episodes,
       count(*) FILTER (title_type = 'tvSeries') AS series,
       count(*) FILTER (title_type = 'tvMiniSeries') AS "mini-series",
       count(*) FILTER (title_type = 'videoGame') AS "video games"
FROM google.imdb.title_basics;

-- @catalog_share [Every title in IMDb by format, 12.75 million rows]
-- donut { x: "format", y: "titles", maxSeries: 6 }
SELECT title_type AS format, count(*) AS titles,
       round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS percent
FROM google.imdb.title_basics
GROUP BY ALL
ORDER BY titles DESC;

/* md
**TV episodes alone account for 77.3% of the whole catalog**, thirteen times as many rows as feature films (5.9%). At the very bottom of the table sits a single orphan row: `tvPilot` has exactly one entry in the entire 12.75-million-row file.

## 1. Peak TV, and the turn

Count new television launches from 1950 to 2025, leaving out partial 2026 and a handful of earlier date quirks, and four formats tell four different stories. TV movies outnumbered series from the 1960s to the 1980s and peaked only in 2016, at 4,011. Regular **TV series climbed to an all-time high of 13,145 new shows in 2020 and then fell five years straight**, down to 8,742 in 2025. Over the same five years, **mini-series surged to a record 5,163** in 2025, claiming more than a third of all new series launches.
*/
;

-- @tv_by_year [New TV titles per year by format, 1950 to 2025]
-- line { x: "year", y: ["series", "mini-series", "TV movies", "TV specials"] }
SELECT make_date(start_year::int, 1, 1) AS year,
       count(*) FILTER (title_type = 'tvSeries') AS series,
       count(*) FILTER (title_type = 'tvMiniSeries') AS "mini-series",
       count(*) FILTER (title_type = 'tvMovie') AS "TV movies",
       count(*) FILTER (title_type = 'tvSpecial') AS "TV specials"
FROM google.imdb.title_basics
WHERE title_type IN ('tvSeries', 'tvMiniSeries', 'tvMovie', 'tvSpecial')
  AND start_year BETWEEN 1950 AND 2025
GROUP BY ALL
ORDER BY year;

/* md
Zoom in on year-over-year changes in new TV series from 2016 to 2025. A waterfall makes the turn unmistakable: **2020 added 1,304 more new series than 2019**, and every single year since has cut hundreds to more than a thousand off the tally, shedding 4,403 annual launches in five years.
*/
;

-- @peak_turn [Year-over-year change in new TV series, 2016 to 2025]
-- waterfall { x: "year", y: "change" }
WITH yearly AS (
  SELECT start_year AS year, count(*) AS shows
  FROM google.imdb.title_basics
  WHERE title_type = 'tvSeries' AND start_year BETWEEN 2015 AND 2025
  GROUP BY ALL
)
SELECT year::varchar AS year,
       shows - lag(shows) OVER (ORDER BY year) AS change
FROM yearly
QUALIFY year >= 2016
ORDER BY year;

/* md
## 2. Most shows are gone by their second year

Only 119,181 of the 304,318 TV series carry an `end_year`, so ongoing shows and unclosed records are missing from the lifespan tally. Among ended series with both years recorded, **54,089 (45.4%) ended in the same calendar year they began**, and another 29,643 ended the year after. Seven in ten ended shows never saw a third calendar year.
*/
;

-- @show_lifespan [Run length of ended TV series, end_year minus start_year]
-- bar { x: "span", y: "shows", sort: "none" }
WITH spans AS (
  SELECT end_year - start_year AS yrs
  FROM google.imdb.title_basics
  WHERE title_type = 'tvSeries' AND start_year IS NOT NULL
    AND end_year IS NOT NULL AND end_year >= start_year
)
SELECT CASE WHEN yrs = 0 THEN 'Same year'
            WHEN yrs = 1 THEN '1 year'
            WHEN yrs BETWEEN 2 AND 4 THEN '2 to 4 yrs'
            WHEN yrs BETWEEN 5 AND 9 THEN '5 to 9 yrs'
            WHEN yrs BETWEEN 10 AND 19 THEN '10 to 19 yrs'
            ELSE '20+ yrs' END AS span,
       count(*) AS shows,
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS percent
FROM spans
GROUP BY ALL
ORDER BY min(yrs);

/* md
Look at the highest-rated shows with at least 100,000 votes and **mini-series claim six of the top fifteen spots**, including **Band of Brothers (9.4)**, **Planet Earth (9.4)**, and **Chernobyl (9.3)** right behind **Breaking Bad (9.5)**. Notice how modern television dominates the top of the table: every show in the top fifteen began in 1999 or later, starting with **The Sopranos**.
*/
;

-- @top_shows [Top 15 TV series and mini-series of all time, 100,000+ votes]
SELECT b.primary_title AS title, b.start_year::varchar AS start,
       b.end_year::varchar AS "end",
       b.title_type AS kind, r.average_rating AS rating, r.num_votes AS votes
FROM google.imdb.title_basics b
JOIN google.imdb.title_ratings r USING (tconst)
WHERE b.title_type IN ('tvSeries', 'tvMiniSeries')
  AND b.start_year IS NOT NULL AND r.num_votes >= 100000
ORDER BY r.average_rating DESC, r.num_votes DESC
LIMIT 15;

/* md
## 3. Built for the broadcast clock

Unlike feature films, television grew up inside fixed broadcast slots. A histogram of 6,000 sampled episodes between 15 and 75 minutes shows **twin towers at 30 and 60 minutes, flanked by the exact commercial-break cuts at 22 and 44 to 45 minutes**. Those five lengths alone cover **61% of the 1990s episodes but only 41% of the 2020s ones**. It looks like streaming, with no slot to fill, loosened the walls.
*/
;

-- @runtime_slots [Distribution of TV episode runtimes in minutes, 1990s vs 2020s]
-- histogram { x: "minutes", color: "era", bins: 60, normalization: "probability", xLabel: "Minutes" }
SELECT era, runtime_minutes AS minutes
FROM (
  SELECT CASE WHEN start_year BETWEEN 1990 AND 1999 THEN '1990s'
              ELSE '2020s' END AS era,
         runtime_minutes
  FROM google.imdb.title_basics
  WHERE title_type = 'tvEpisode'
    AND (start_year BETWEEN 1990 AND 1999 OR start_year BETWEEN 2020 AND 2025)
    AND runtime_minutes BETWEEN 15 AND 75
) USING SAMPLE reservoir(6000 ROWS) REPEATABLE (7);

/* md
## 4. From game shows to reality TV and prestige drama

Split the genre list across every TV series since 1950 and plot the share by decade as a heatmap. **Game shows fell from 8.3% in the 1950s to 2.8% in the 2010s**, while **reality TV leaped nearly fivefold in a single decade**, from 2.7% in the 1990s to 12.6% in the 2000s and 13.2% in the 2010s. In the 2020s, drama climbed back to **23.9%**, retaking the lead from comedy (21.5%).
*/
;

-- @tv_genres [Share of new TV series carrying each genre by decade, %, 1950 to 2025]
-- heatmap { x: "decade", y: "genre", value: "percent" }
WITH g AS (
  SELECT start_year // 10 * 10 AS decade,
         unnest(string_split(genres, ',')) AS genre
  FROM google.imdb.title_basics
  WHERE title_type = 'tvSeries' AND start_year BETWEEN 1950 AND 2025
    AND genres IS NOT NULL
), totals AS (
  SELECT start_year // 10 * 10 AS decade, count(*) AS shows
  FROM google.imdb.title_basics
  WHERE title_type = 'tvSeries' AND start_year BETWEEN 1950 AND 2025
    AND genres IS NOT NULL
  GROUP BY ALL
)
SELECT g.decade::varchar AS decade, g.genre,
       round(100.0 * count(*) / any_value(t.shows), 1) AS percent
FROM g JOIN totals t USING (decade)
WHERE g.genre IN ('Drama', 'Comedy', 'Documentary', 'Reality-TV',
                  'Talk-Show', 'Animation', 'News', 'Game-Show')
GROUP BY ALL
ORDER BY decade, genre;

/* md
## 5. The surprise residents: 50,000 video games

Tucked inside the same table are **49,972 video games**, stretching back to two entries in the 1940s and six in the 1950s before surging to **14,921 releases in the 2010s**. Compare ratings across every format with 1,000 or more votes and a wide gap opens up: **TV episodes (8.00) and video games (7.92) average nearly two full points higher than feature films (6.23)** and TV movies (6.19). It looks like devoted fans rate single episodes and games, while everybody has an opinion on a movie.
*/
;

-- @games_by_decade [Video games cataloged in IMDb by decade, 1940 to 2025]
-- area { x: "decade", y: "games" }
SELECT make_date((start_year // 10 * 10)::int, 1, 1) AS decade, count(*) AS games
FROM google.imdb.title_basics
WHERE title_type = 'videoGame' AND start_year BETWEEN 1940 AND 2025
GROUP BY ALL
ORDER BY decade;

-- @format_ratings [Average IMDb rating by format, titles with 1,000+ votes]
-- bar { x: "format", y: "average rating", sort: "none", yLabel: "Average rating" }
SELECT b.title_type AS format, count(*) AS titles,
       round(avg(r.average_rating), 2) AS "average rating",
       round(median(r.average_rating), 2) AS median
FROM google.imdb.title_basics b
JOIN google.imdb.title_ratings r USING (tconst)
WHERE r.num_votes >= 1000
GROUP BY ALL
ORDER BY "average rating" DESC;

/* md
## 6. Reused titles, word counts, and the year 2115

How long is a title? Measuring every non-episode release from 2020 to 2025 shows **TV specials average 5.26 words**, while **TV series stay punchy at 3.09 words**. Annual broadcasts also dominate the list of reused TV titles since 1980, led by the BBC's **Children in Need (43)**, Australia's **Carols in the Domain (41)**, Japan's New Year's Eve special **Yukutoshi kurutoshi (35)**, and **Macy's Thanksgiving Day Parade (31)**.
*/
;

-- @title_words [Average word count in titles by format, 2020 to 2025]
-- bar { x: "format", y: "avg words", sort: "none" }
SELECT title_type AS format,
       round(avg(len(string_split(trim(primary_title), ' '))), 2) AS "avg words",
       round(median(len(string_split(trim(primary_title), ' '))), 1) AS median
FROM google.imdb.title_basics
WHERE title_type IN ('movie', 'tvSeries', 'tvMiniSeries',
                     'tvMovie', 'tvSpecial', 'videoGame')
  AND start_year BETWEEN 2020 AND 2025
GROUP BY ALL
ORDER BY "avg words" DESC;

-- @reused_titles [Most reused TV titles, 1980 to 2025]
-- bar { x: "title", y: "uses", sort: "none" }
SELECT CASE WHEN primary_title LIKE 'The Kennedy Center Honors%'
              THEN 'Kennedy Center Honors'
            ELSE primary_title END AS title,
       count(*) AS uses
FROM google.imdb.title_basics
WHERE title_type IN ('tvSeries', 'tvMiniSeries', 'tvMovie', 'tvSpecial')
  AND start_year BETWEEN 1980 AND 2025
GROUP BY ALL
ORDER BY uses DESC, title
LIMIT 12;

/* md
The catalog even reaches into the next century. Filter for titles dated 2030 and beyond and you find **Avatar 5** (2031), **UEFA Euro 2032**, a TV episode dated 2033, and at the very top of the timeline **100 Years**, a short film locked in a time-capsule safe until **2115**.
*/
;

-- @future_titles [Titles announced for 2030 and beyond]
SELECT start_year AS year, title_type AS format, primary_title AS title, genres
FROM google.imdb.title_basics
WHERE start_year >= 2030
ORDER BY start_year DESC, primary_title
LIMIT 15;

/* md
## 7. Browse any format and decade

Pick a format and a decade below to see its highest-rated titles with at least 10,000 votes. In the default view (`tvSeries` from the 2010s), **Bluey (9.3)** edges out **Game of Thrones (9.2)**, **Sherlock (9.0)**, and **Better Call Saul (9.0)**. Switch the controls to explore classic 1950s television, 2000s mini-series, or the highest-rated video games of any decade.
*/
;

/* input
name: format
label: Format
type: dropdown
options: [tvSeries, tvMiniSeries, videoGame, tvSpecial, tvMovie]
default: tvSeries
*/
;

/* input
name: decade
label: Decade
type: dropdown
options: [1950, 1960, 1970, 1980, 1990, 2000, 2010, 2020]
default: 2010
*/
;

-- @explore_decade [Highest-rated titles for the chosen format and decade, 10,000+ votes]
SELECT b.primary_title AS title, b.start_year::varchar AS start,
       b.end_year::varchar AS "end",
       r.average_rating AS rating, r.num_votes AS votes
FROM google.imdb.title_basics b
JOIN google.imdb.title_ratings r USING (tconst)
WHERE b.title_type = {{format}}
  AND b.start_year BETWEEN {{decade}} AND {{decade}} + 9
  AND r.num_votes >= 10000
ORDER BY r.average_rating DESC, r.num_votes DESC
LIMIT 15;

/* md
**Try next:** switch the controls above to `videoGame` in `2010` or `tvMiniSeries` in `2000`, or widen the era filter in `@runtime_slots` to include the `1970s` and `2000s`.

Data: [IMDb non-commercial datasets](https://datasets.imdbws.com/), `title_basics` and `title_ratings`, published as Iceberg tables by Google.
*/
;
