/* md
# Movies by the numbers

IMDb lists **755,312 feature films** going back to 1894, tucked inside a catalog of 12.75 million titles alongside 1.71 million user rating rows. Put the two tables together and a century of cinema turns into shapes you can measure: wars, pandemics, forgotten genres, and the trick behind every top-ten list.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @totals [A century of feature films in four numbers]
-- metric { y: ["movies", "with a year", "median minutes", "rated movies"] }
SELECT count(*) AS movies,
       count(start_year) AS "with a year",
       round(median(runtime_minutes) FILTER (runtime_minutes BETWEEN 40 AND 300))
         AS "median minutes",
       (SELECT count(*)
        FROM google.imdb.title_basics b
        JOIN google.imdb.title_ratings r USING (tconst)
        WHERE b.title_type = 'movie') AS "rated movies"
FROM google.imdb.title_basics
WHERE title_type = 'movie';

/* md
About 113,000 movie rows have no release year, mostly unreleased or unverified entries, and **only 46% of films have any IMDb rating at all**. Count the movies with a release year up to 2025, leaving out partial 2026 and future announcements, and history shows up as dents in the curve.
*/
;

-- @by_year [Feature films released per year, 1894 to 2025]
-- area { x: "year", y: "movies" }
SELECT make_date(start_year, 1, 1) AS year, count(*) AS movies
FROM google.imdb.title_basics
WHERE title_type = 'movie' AND start_year BETWEEN 1894 AND 2025
GROUP BY ALL
ORDER BY ALL;

/* md
**World War II** cut output in half, from 2,248 films in 1936 to 1,129 in 1945. After 2000, digital cameras sent production vertical, until **2020 knocked 14% off the tally** (19,558 in 2019 down to 16,789) before it climbed to a record 21,429 films in 2024.

## 1. Did movies really get longer?

People complain that films keep stretching past two hours. Across the whole catalog, **the median movie hit 90 minutes in the 1950s and never moved**. Split out the films audiences actually watch and a different story appears: movies with 25,000 or more votes jumped from a 105-minute median in the 2000s to **114 minutes in the 2020s**, matching the roadshow epics of the 1960s.
*/
;

-- @runtimes [Median movie runtime in minutes by decade, 1920 to 2025]
-- line { x: "decade", y: ["all movies", "1,000+ votes", "25,000+ votes"], yLabel: "Minutes" }
WITH rated AS (
  SELECT b.start_year // 10 * 10 AS decade, b.runtime_minutes, r.num_votes
  FROM google.imdb.title_basics b
  JOIN google.imdb.title_ratings r USING (tconst)
  WHERE b.title_type = 'movie' AND b.start_year BETWEEN 1920 AND 2025
    AND b.runtime_minutes BETWEEN 40 AND 300 AND r.num_votes >= 1000
), all_m AS (
  SELECT start_year // 10 * 10 AS decade,
         round(median(runtime_minutes)) AS "all movies"
  FROM google.imdb.title_basics
  WHERE title_type = 'movie' AND start_year BETWEEN 1920 AND 2025
    AND runtime_minutes BETWEEN 40 AND 300
  GROUP BY ALL
), pop_m AS (
  SELECT decade,
         round(median(runtime_minutes)) AS "1,000+ votes",
         round(median(runtime_minutes) FILTER (num_votes >= 25000)) AS "25,000+ votes"
  FROM rated
  GROUP BY ALL
)
SELECT decade::varchar AS decade, "all movies", "1,000+ votes", "25,000+ votes"
FROM all_m JOIN pop_m USING (decade)
ORDER BY decade;

/* md
We trimmed runtimes to 40 through 300 minutes above because the raw column has genuine outliers. Experimental documentaries sit at the far end: **Logistics (2012) runs for 51,420 minutes, or 35.7 days**, following the production of a pedometer in reverse real time.
*/
;

-- @marathon [The ten longest movies in IMDb, 5,000 minutes and up]
SELECT primary_title AS title, start_year AS year, runtime_minutes AS minutes,
       round(runtime_minutes / 60.0, 1) AS hours,
       round(runtime_minutes / 1440.0, 1) AS days, genres
FROM google.imdb.title_basics
WHERE title_type = 'movie' AND runtime_minutes >= 5000
ORDER BY runtime_minutes DESC
LIMIT 10;

/* md
## 2. Genres that rose and vanished

Each film carries up to three comma-separated genres. Splitting that string with `unnest(string_split(genres, ','))` turns the catalog into a history of taste. **Westerns fell from 9.6% of all films in the 1920s to 0.3% in the 2020s**, musicals peaked at 7.1% in the 1940s, and film noir flared briefly in the 1940s and 1950s before vanishing. In their place, **documentaries surged to 34.6% of all movies in the 2010s** and horror grew tenfold to 8.4%.
*/
;

-- @genre_history [Share of movies carrying each genre by decade, %, 1920 to 2025]
-- line { x: "decade", y: "percent", color: "genre", yLabel: "Share of movies (%)" }
WITH tagged AS (
  SELECT start_year // 10 * 10 AS decade,
         unnest(string_split(genres, ',')) AS genre
  FROM google.imdb.title_basics
  WHERE title_type = 'movie' AND start_year BETWEEN 1920 AND 2025
    AND genres IS NOT NULL
), totals AS (
  SELECT start_year // 10 * 10 AS decade, count(*) AS movies
  FROM google.imdb.title_basics
  WHERE title_type = 'movie' AND start_year BETWEEN 1920 AND 2025
    AND genres IS NOT NULL
  GROUP BY ALL
)
SELECT t.decade::varchar AS decade, t.genre,
       round(100.0 * count(*) / any_value(tot.movies), 1) AS percent
FROM tagged t JOIN totals tot USING (decade)
WHERE t.genre IN ('Documentary', 'Horror', 'Western', 'Musical', 'Sci-Fi', 'Film-Noir')
GROUP BY ALL
ORDER BY decade, t.genre;

/* md
Audience scores split the genres just as sharply. Among genres with at least 1,000 movies holding 1,000 or more votes, **documentaries sit at the top with a 7.19 average** while **horror sits alone at the bottom at 5.25**, nearly two full points lower. Sci-fi (5.43) and thrillers (5.82) trail too, likely because low-budget genre entries still attract plenty of votes.
*/
;

-- @genre_ratings [Highest and lowest rated genres, movies with 1,000+ votes]
-- bar { x: "genre", y: "average rating", sort: "none", yLabel: "Average rating" }
WITH g AS (
  SELECT unnest(string_split(b.genres, ',')) AS genre, r.average_rating
  FROM google.imdb.title_basics b
  JOIN google.imdb.title_ratings r USING (tconst)
  WHERE b.title_type = 'movie' AND b.genres IS NOT NULL AND r.num_votes >= 1000
), stats AS (
  SELECT genre, count(*) AS movies,
         round(avg(average_rating), 2) AS "average rating",
         round(median(average_rating), 2) AS median
  FROM g
  GROUP BY ALL
  HAVING count(*) >= 1000
)
SELECT genre, movies, "average rating", median
FROM stats
QUALIFY row_number() OVER (ORDER BY "average rating" DESC) <= 6
  OR row_number() OVER (ORDER BY "average rating" ASC) <= 6
ORDER BY "average rating" DESC;

/* md
## 3. Were old movies better, or just better remembered?

Take movies with at least 1,000 votes and old cinema looks unbeatable: the 1920s average **7.03**, while the 2010s average **6.07**. Now drop the vote threshold and look at *every* rated movie. The slope flips completely: **all rated movies rise from 5.83 in the 1920s to 6.24 in the 2020s**. Only 1.1% of 1920s films ever reached 1,000 votes, because almost nobody goes back to watch a forgotten silent potboiler. The old films that survive in modern memory are the classics.
*/
;

-- @survivorship [Average movie rating by decade: all rated vs 1,000+ votes, 1920 to 2025]
-- line { x: "decade", y: ["1,000+ votes", "all rated"], yLabel: "Average rating" }
WITH all_m AS (
  SELECT start_year // 10 * 10 AS decade, count(*) AS total_movies
  FROM google.imdb.title_basics
  WHERE title_type = 'movie' AND start_year BETWEEN 1920 AND 2025
  GROUP BY ALL
), rated_m AS (
  SELECT b.start_year // 10 * 10 AS decade,
         count(*) FILTER (r.num_votes >= 1000) AS over_1k,
         round(avg(r.average_rating), 2) AS "all rated",
         round(avg(r.average_rating) FILTER (r.num_votes >= 1000), 2) AS "1,000+ votes"
  FROM google.imdb.title_basics b
  JOIN google.imdb.title_ratings r USING (tconst)
  WHERE b.title_type = 'movie' AND b.start_year BETWEEN 1920 AND 2025
  GROUP BY ALL
)
SELECT decade::varchar AS decade, "1,000+ votes", "all rated",
       round(100.0 * over_1k / total_movies, 1) AS "% reaching 1k votes"
FROM all_m JOIN rated_m USING (decade)
ORDER BY decade;

/* md
## 4. What movies get called, and the sequel penalty

Filmmakers return to the same stark one-word titles over and over. Between 2000 and 2025 alone, **43 separate feature films were titled Home**, followed by Broken (40) and Alone (39). Almost every top title is a single word of mood or return.
*/
;

-- @common_titles [Most reused movie titles, 2000 to 2025]
-- bar { x: "title", y: "movies", sort: "none" }
SELECT primary_title AS title, count(*) AS movies
FROM google.imdb.title_basics
WHERE title_type = 'movie' AND start_year BETWEEN 2000 AND 2025
GROUP BY ALL
ORDER BY movies DESC, title
LIMIT 12;

/* md
A regular expression picks out numbered sequels ending in a digit or Roman numeral (`2` to `9`, `II` to `V`, or `Part 2`). Among movies with at least 5,000 votes since 1980, **sequels have trailed non-sequels in every single decade**, by 0.41 to 0.87 points.
*/
;

-- @sequels [Average rating of numbered sequels (bar) vs other films (line), 1980 to 2025]
-- bullet { x: "decade", y: "sequels", target: "other films", sort: "none" }
WITH m AS (
  SELECT b.start_year // 10 * 10 AS decade, b.primary_title, r.average_rating
  FROM google.imdb.title_basics b
  JOIN google.imdb.title_ratings r USING (tconst)
  WHERE b.title_type = 'movie' AND b.start_year BETWEEN 1980 AND 2025
    AND r.num_votes >= 5000
), tagged AS (
  SELECT decade, average_rating,
         regexp_matches(primary_title,
           '(\s([2-9]|II|III|IV|V)|Part\s+([2-9]|II|III))$') AS is_seq
  FROM m
)
SELECT decade::varchar AS decade,
       count(*) FILTER (is_seq) AS "sequel count",
       round(avg(average_rating) FILTER (is_seq), 2) AS sequels,
       round(avg(average_rating) FILTER (NOT is_seq), 2) AS "other films"
FROM tagged
GROUP BY ALL
ORDER BY decade;

/* md
## 5. Why IMDb does not sort by raw average

Plot 3,000 sampled movies by their log vote count and rating and the cloud narrows into a wedge. Near 1,000 votes (`log10 = 3`), scores span almost the whole scale. As vote counts climb past **500,000 (`log10 = 5.7`), the cloud tightens near the top**: people rarely line up by the half-million to rate a movie they hated.
*/
;

-- @rating_vs_votes [Rating vs log10 votes, 3,000 sampled movies with 1,000+ votes]
-- scatter { x: "log10 votes", y: "rating", color: "tier", xLabel: "log10(votes)" }
SELECT round(log10(num_votes), 2) AS "log10 votes",
       average_rating AS rating,
       CASE WHEN num_votes >= 500000 THEN '500k+ votes'
            WHEN num_votes >= 25000 THEN '25k to 500k'
            ELSE '1k to 25k' END AS tier
FROM (
  SELECT r.num_votes, r.average_rating
  FROM google.imdb.title_basics b
  JOIN google.imdb.title_ratings r USING (tconst)
  WHERE b.title_type = 'movie' AND r.num_votes >= 1000
) USING SAMPLE reservoir(3000 ROWS) REPEATABLE (7);

/* md
That wide left edge breaks any naive top-ten list. Sort by plain average above 1,000 votes and **the top spots fill up with brand-new 2026 releases holding 1,000 to 2,100 votes**. Apply IMDb's Bayesian weighted formula `(v * R + m * C) / (v + m)` with `m = 25,000` and the familiar canon returns at once, led by **The Shawshank Redemption (9.28)**, **The Godfather (9.17)**, and **The Dark Knight (9.08)**.
*/
;

-- @plain_vs_weighted [Top 6 movies by raw average vs IMDb Bayesian weighted score (m = 25,000)]
WITH scored AS (
  SELECT b.tconst, r.average_rating AS raw, r.num_votes AS votes,
         round((r.num_votes * r.average_rating + 25000 * avg(r.average_rating) OVER ())
           / (r.num_votes + 25000), 2) AS weighted
  FROM google.imdb.title_basics b
  JOIN google.imdb.title_ratings r USING (tconst)
  WHERE b.title_type = 'movie' AND r.num_votes >= 1000
), ranked AS (
  SELECT tconst, raw, weighted, votes,
         row_number() OVER (ORDER BY raw DESC, votes DESC) AS raw_rank,
         row_number() OVER (ORDER BY weighted DESC, votes DESC) AS w_rank
  FROM scored
  QUALIFY raw_rank <= 6 OR w_rank <= 6
)
SELECT CASE WHEN r.raw_rank <= 6 THEN '1 raw average' ELSE '2 weighted' END AS ranking,
       CASE WHEN r.raw_rank <= 6 THEN r.raw_rank ELSE r.w_rank END AS rank,
       b.primary_title AS title, b.start_year AS year, r.raw, r.weighted, r.votes
FROM ranked r
JOIN google.imdb.title_basics b USING (tconst)
ORDER BY ranking, rank;

/* md
## 6. Pick a genre and a vote floor

Use the controls below to explore any genre at any scale. Raise the minimum votes to see the universal crowd-pleasers, or lower it to surface hidden gems such as **Lucia (2013, 8.3)** sitting right beside **Inception (8.8)** and **2001: A Space Odyssey (8.3)** in Sci-Fi.
*/
;

/* input
name: genre
label: Genre
type: dropdown
options: [Sci-Fi, Drama, Comedy, Action, Horror, Documentary, Crime, Thriller, Animation, Romance, Western]
default: Sci-Fi
*/
;

/* input
name: min_votes
label: Minimum votes
type: slider
min: 1000
max: 100000
step: 5000
default: 10000
*/
;

-- @pick_distribution [Rating distribution for the chosen genre and vote floor]
-- histogram { x: "rating", bins: 30, xLabel: "IMDb rating" }
SELECT r.average_rating AS rating
FROM google.imdb.title_basics b
JOIN google.imdb.title_ratings r USING (tconst)
WHERE b.title_type = 'movie' AND r.num_votes >= {{min_votes}}
  AND contains(b.genres, {{genre}});

-- @pick_top [Highest-rated movies matching the chosen genre and vote floor]
SELECT b.primary_title AS title, b.start_year AS year,
       r.average_rating AS rating, r.num_votes AS votes
FROM google.imdb.title_basics b
JOIN google.imdb.title_ratings r USING (tconst)
WHERE b.title_type = 'movie' AND r.num_votes >= {{min_votes}}
  AND contains(b.genres, {{genre}})
ORDER BY r.average_rating DESC, r.num_votes DESC
LIMIT 15;

/* md
**Try next:** switch the genre to `Horror` or `Documentary` above and watch the histogram slide two full points, or change `m = 25000` in `@plain_vs_weighted` to `100000` to see how much harder it gets for smaller classics to hold a top-six spot.

Data: [IMDb non-commercial datasets](https://datasets.imdbws.com/), `title_basics` and `title_ratings`, published as Iceberg tables by Google.
*/
;
