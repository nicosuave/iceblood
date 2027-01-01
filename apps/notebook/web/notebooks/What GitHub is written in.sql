/* md
# What GitHub is written in

Every open-source repository on GitHub carries a language breakdown in bytes, a detected license, and a community around it. These public tables hold **3.33 million licensed repositories**, 10.1 terabytes of code across 502 languages, and a separate sample of repositories with watcher counts.

Run any cell with *Ctrl* or *Cmd* and *Enter*, edit the SQL, or switch to **App** at the top to view the charts on their own.
*/
;

-- @totals [Licensed GitHub in four numbers]
-- metric { y: ["repositories", "languages", "terabytes", "licenses"] }
WITH u AS (
  SELECT unnest(language) AS lang
  FROM google.github_repos.languages
)
SELECT (SELECT count(*) FROM google.github_repos.languages) AS repositories,
       count(DISTINCT lang.name) AS languages,
       round(sum(lang.bytes) / 1e12, 1) AS terabytes,
       (SELECT count(DISTINCT license) FROM google.github_repos.licenses) AS licenses
FROM u;

/* md
## 1. Two ways to win

Count how many repositories use a language and the web runs away with it. **JavaScript appears in 1.10 million repositories**, a third of the entire table, followed by CSS, HTML, Shell, and Python. C sits down in ninth place.
*/
;

-- @by_repos [Top 12 languages by repository count]
-- bar { x: "language", y: "repositories", sort: "none" }
WITH u AS (
  SELECT unnest(language) AS lang
  FROM google.github_repos.languages
)
SELECT lang.name AS language, count(*) AS repositories
FROM u
GROUP BY ALL
ORDER BY repositories DESC
LIMIT 12;

/* md
Now weigh the same languages by bytes of source code instead of repository count, and the leaderboard flips upside down. **C accounts for 5,931 GB, or 59% of all code in the table**, nearly five times JavaScript's 1,240 GB.
*/
;

-- @by_bytes [Top 12 languages by gigabytes of code]
-- bar { x: "language", y: "gigabytes", sort: "none" }
WITH u AS (
  SELECT unnest(language) AS lang
  FROM google.github_repos.languages
)
SELECT lang.name AS language, round(sum(lang.bytes) / 1e9, 1) AS gigabytes
FROM u
GROUP BY ALL
ORDER BY gigabytes DESC
LIMIT 12;

/* md
Why does C outweigh everything else when it is only ninth by repository count? Bucket the 293,231 C repositories by how much C they contain. **Repositories with 100 MB or more of C are only 4.5% of C projects, yet they hold 93.2% of all C bytes**, while the 60.4% under 100 KB add up to 0.1%.
*/
;

-- @c_skew [C repositories vs C bytes by repository size, in %]
-- bar { x: "size bucket", y: ["share of repos %", "share of bytes %"], sort: "none", stacked: false }
WITH c_repos AS (
  SELECT list_sum(list_transform(
           list_filter(language, LAMBDA x: x.name = 'C'),
           LAMBDA x: x.bytes
         )) AS b
  FROM google.github_repos.languages
), buckets AS (
  SELECT CASE WHEN b < 10000 THEN '1 Under 10 KB'
              WHEN b < 100000 THEN '2 10 to 100 KB'
              WHEN b < 1000000 THEN '3 100 KB to 1 MB'
              WHEN b < 10000000 THEN '4 1 to 10 MB'
              WHEN b < 100000000 THEN '5 10 to 100 MB'
              ELSE '6 100 MB+' END AS bucket,
         count(*) AS repos,
         sum(b) AS bytes
  FROM c_repos
  WHERE b IS NOT NULL
  GROUP BY ALL
)
SELECT bucket AS "size bucket",
       round(100.0 * repos / sum(repos) OVER (), 1) AS "share of repos %",
       round(100.0 * bytes / sum(bytes) OVER (), 1) AS "share of bytes %"
FROM buckets
ORDER BY bucket;

/* md
## 2. Single-language projects and empty shells

Many repositories are simple. **1.20 million projects use a single language**, and the curve falls steeply after that. The surprise sits at zero: **368,341 repositories (11.1%) have no detected language at all**, typically because they are empty or hold only Markdown, JSON, and documentation that GitHub's classifier skips.
*/
;

-- @lang_count [Repositories by number of detected languages, 0 to 12]
-- area { x: "languages", y: "repositories" }
SELECT len(language) AS languages, count(*) AS repositories
FROM google.github_repos.languages
WHERE len(language) <= 12
GROUP BY ALL
ORDER BY ALL;

/* md
## 3. Languages that travel together

Few languages live alone. For each row language below, the heatmap shows what percent of its repositories also contain the column language. **82.7% of CSS projects and 74.2% of HTML projects also use JavaScript**, while only 60.7% of JavaScript projects include CSS because of server and CLI packages. C and C++ pair tightly in both directions, and more than half of C repositories carry Shell scripts.
*/
;

-- @pairs [Percent of repositories with row language that also use column language]
-- heatmap { x: "also uses", y: "when repo has", value: "percent" }
WITH filtered AS (
  SELECT list_filter(
           list_transform(language, LAMBDA x: x.name),
           LAMBDA n: n IN ('JavaScript', 'CSS', 'HTML', 'Shell', 'Python',
                           'Ruby', 'Java', 'PHP', 'C', 'C++')
         ) AS langs
  FROM google.github_repos.languages
  WHERE len(language) > 0
), tagged AS (
  SELECT row_number() OVER () AS rid, langs
  FROM filtered
  WHERE len(langs) > 0
), flat AS (
  SELECT rid, unnest(langs) AS lang
  FROM tagged
), totals AS (
  SELECT lang, count(*) AS total_repos
  FROM flat
  GROUP BY ALL
)
SELECT a.lang AS "also uses", b.lang AS "when repo has",
       round(100.0 * count(*) / any_value(t.total_repos), 1) AS percent
FROM flat a
JOIN flat b ON a.rid = b.rid AND a.lang <> b.lang
JOIN totals t ON b.lang = t.lang
GROUP BY a.lang, b.lang
ORDER BY b.lang, a.lang;

/* md
## 4. Every language has a license culture

This dataset only includes repositories with a recognized open-source license, 15 in all. **MIT alone covers 1.70 million repositories (51.0%)**, ahead of Apache 2.0 at 495,134 and GPL 2.0 and 3.0 at roughly 341,000 each.
*/
;

-- @licenses [Licensed repositories by license]
-- donut { x: "license", y: "repositories", maxSeries: 7 }
SELECT license, count(*) AS repositories
FROM google.github_repos.licenses
GROUP BY ALL
ORDER BY repositories DESC;

/* md
Assign each repository its primary language (the one with the most bytes) and join it to `licenses`. **Every ecosystem has a distinct legal tribe**: Swift (80.3%), Ruby (77.7%), Objective-C (72.8%), and JavaScript (71.7%) overwhelmingly choose MIT; Java leans Apache 2.0 (42.3%); C (52.5%) and R (45.5%) lean GPL; and Haskell is an outlier where nearly half of all projects (48.4%) pick BSD.
*/
;

-- @culture [Share of each primary language's repositories by license family, in %]
-- heatmap { x: "license", y: "language", value: "percent" }
WITH prim AS (
  SELECT repo_name,
         list_reduce(language, LAMBDA a, b: if(b.bytes > a.bytes, b, a)).name AS language
  FROM google.github_repos.languages
  WHERE len(language) > 0
), labeled AS (
  SELECT p.language,
         CASE WHEN l.license = 'mit' THEN 'MIT'
              WHEN l.license = 'apache-2.0' THEN 'Apache 2.0'
              WHEN l.license IN ('gpl-2.0', 'gpl-3.0', 'agpl-3.0') THEN 'GPL / AGPL'
              WHEN l.license IN ('lgpl-2.1', 'lgpl-3.0') THEN 'LGPL'
              WHEN l.license IN ('bsd-2-clause', 'bsd-3-clause') THEN 'BSD'
              ELSE 'Other' END AS license
  FROM prim p
  JOIN google.github_repos.licenses l USING (repo_name)
  WHERE p.language IN ('Swift', 'Ruby', 'Objective-C', 'JavaScript', 'Rust', 'Go',
                       'Python', 'Java', 'PHP', 'C++', 'R', 'C', 'Haskell')
)
SELECT language, license,
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY language), 1) AS percent
FROM labeled
GROUP BY ALL
ORDER BY language, license;

/* md
## 5. Stars, licenses, and newer ecosystems

The `sample_repos` table holds repositories with watcher counts (`watch_count`, used here as stars), starting at 2. Many have no match in `licenses`, either because they lack a standard license file or because the tables were captured at different times. Among projects up to 100 stars, **repositories with MIT, Apache 2.0, or BSD sit consistently to the right of GPL and unlicensed repositories**.
*/
;

-- @star_ecdf [Stars per repository by license, 3,000 sampled repos up to 100 stars]
-- ecdf { x: "stars", color: "license" }
SELECT license, stars
FROM (
  SELECT CASE WHEN l.license = 'mit' THEN 'MIT'
              WHEN l.license = 'apache-2.0' THEN 'Apache 2.0'
              WHEN l.license IN ('gpl-2.0', 'gpl-3.0') THEN 'GPL'
              WHEN l.license IN ('bsd-2-clause', 'bsd-3-clause') THEN 'BSD'
              ELSE 'No license' END AS license,
         r.watch_count AS stars
  FROM google.github_repos.sample_repos r
  LEFT JOIN google.github_repos.licenses l USING (repo_name)
  WHERE r.watch_count <= 100
    AND (l.license IS NULL OR l.license IN ('mit', 'apache-2.0', 'gpl-2.0', 'gpl-3.0',
                                            'bsd-2-clause', 'bsd-3-clause'))
) USING SAMPLE reservoir(3000 ROWS) REPEATABLE (7);

/* md
Joining `sample_repos` to `languages` shows how stars vary by primary language for ecosystems with at least 500 sampled repositories. **TypeScript (average 100.1 stars, median 9) and Swift (average 78.1, median 10) lead the field**, well ahead of older ecosystems like PHP (21.6), C (22.6), and Haskell (14.8). It looks like newer languages attracted concentrated attention on fewer, higher-profile repositories.
*/
;

-- @lang_stars [Median vs average stars by primary language, languages with 500+ sampled repos]
-- scatter { x: "median stars", y: "average stars", labels: "language" }
WITH prim AS (
  SELECT r.watch_count AS stars,
         list_reduce(g.language, LAMBDA a, b: if(b.bytes > a.bytes, b, a)).name AS language
  FROM google.github_repos.sample_repos r
  JOIN google.github_repos.languages g USING (repo_name)
  WHERE len(g.language) > 0
)
SELECT language, count(*) AS repositories,
       median(stars) AS "median stars",
       round(avg(stars), 1) AS "average stars"
FROM prim
GROUP BY ALL
HAVING count(*) >= 500
ORDER BY "average stars" DESC;

/* md
## 6. The esoteric tail

Beyond the top languages stretch hundreds of rare, vintage, and joke languages. There are **831 Brainfuck repositories, 666 in COBOL, 109 in LOLCODE, and 8 in Befunge**, alongside single-repository languages like Curry (25 bytes). One quirk of the raw data stands out: **FORTRAN (3,716 repos) and Fortran (2,841 repos) appear as two separate languages**, left behind when the uppercase label was renamed.
*/
;

-- @tail [Selected vintage, esoteric, and rare languages across all 3.33M repositories]
WITH filtered AS (
  SELECT repo_name,
         list_filter(
           language,
           LAMBDA x: x.name IN ('FORTRAN', 'Fortran', 'Ada', 'Forth', 'Brainfuck', 'COBOL',
                                'LOLCODE', 'Befunge', 'Gleam', 'Cairo', 'Vyper', 'Curry')
         ) AS hits
  FROM google.github_repos.languages
  WHERE len(language) > 0
), u AS (
  SELECT repo_name, unnest(hits) AS lang
  FROM filtered
  WHERE len(hits) > 0
)
SELECT lang.name AS language, count(*) AS repositories,
       format_bytes(sum(lang.bytes)) AS "total code",
       arg_max(repo_name, lang.bytes) AS "largest repository"
FROM u
GROUP BY ALL
ORDER BY repositories DESC;

/* md
## 7. Pick a language

Choose any language below to see which companions appear alongside it across all 3.33 million repositories, and which repositories primarily written in it earned the most stars in `sample_repos`.
*/
;

/* input
name: lang
label: Language
type: dropdown
options: [Rust, Python, JavaScript, TypeScript, Go, C, Java, Ruby, Swift, Haskell]
default: Rust
*/
;

-- @companions [Top 10 companion languages in repositories that use the chosen language, in %]
-- bar { x: "companion", y: "percent", sort: "none" }
WITH chosen AS (
  SELECT language
  FROM google.github_repos.languages
  WHERE list_contains(list_transform(language, LAMBDA x: x.name), {{lang}})
), total AS (
  SELECT count(*) AS n FROM chosen
), flat AS (
  SELECT unnest(language).name AS companion
  FROM chosen
)
SELECT companion, count(*) AS repositories,
       round(100.0 * count(*) / (SELECT n FROM total), 1) AS percent
FROM flat
WHERE companion <> {{lang}}
GROUP BY ALL
ORDER BY repositories DESC
LIMIT 10;

-- @top_starred [Top 10 starred repositories primarily written in the chosen language]
WITH matched AS (
  SELECT r.repo_name, r.watch_count AS stars, g.language
  FROM google.github_repos.sample_repos r
  JOIN google.github_repos.languages g USING (repo_name)
  WHERE r.watch_count >= 25
    AND list_contains(list_transform(g.language, LAMBDA x: x.name), {{lang}})
)
SELECT repo_name AS repository, stars, len(language) AS languages,
       format_bytes(list_sum(list_transform(language, LAMBDA x: x.bytes))) AS "total code"
FROM matched
WHERE list_sum(list_transform(
        list_filter(language, LAMBDA x: x.name = {{lang}}),
        LAMBDA x: x.bytes
      )) = list_max(list_transform(language, LAMBDA x: x.bytes))
ORDER BY stars DESC
LIMIT 10;

/* md
**Try next:** switch the dropdown to `Haskell` or `Swift` to compare their companion languages, or replace the language list in `@tail` to search for your favorite niche language.

Data: [GitHub Public Dataset](https://cloud.google.com/blog/topics/public-datasets/github-on-bigquery-analyze-all-the-open-source-code), published as public Iceberg tables (`google.github_repos.languages`, `licenses`, and `sample_repos`).
*/
;
