/* md
# Reading code with SQL

GitHub's public file tables split the world into two views: **72.9 million file paths** across repositories (`sample_files`), and **2.91 million deduplicated file blobs** (`sample_contents`) where each row is one unique file and `copies` counts how many times those exact bytes appear across GitHub.

Reading the `content` column of all 2.91 million blobs would pull gigabytes over the wire. Every query below stays fast by using metadata columns (`sample_path`, `size`, `copies`, `mode`) across millions of rows, and reading `content` only after tight filters prune most files away.
*/
;

-- @totals [GitHub's file tables in four numbers]
-- metric { y: ["file paths", "unique blobs", "total copies", "unique GB"] }
SELECT (SELECT count(*) FROM google.github_repos.sample_files) AS "file paths",
       count(*) AS "unique blobs",
       sum(copies) AS "total copies",
       round(sum(size) / 1e9, 1) AS "unique GB"
FROM google.github_repos.sample_contents;

/* md
## 1. Unique files vs copied files

Compare how many unique files an extension has against how many times each file is copied. **Java leads in unique files (260,578) with just 10 copies per file, while C averages 264 copies per file and PNG averages 154**. Kernel headers, C source trees, JavaScript packages, and icon packs get duplicated across repositories far more often than Java classes.
*/
;

-- @extensions [Top 16 extensions: unique blobs vs average copies per blob]
-- scatter { x: "unique files", y: "copies per file", labels: "extension" }
SELECT lower(regexp_extract(sample_path, '\.([A-Za-z0-9_+]+)$', 1)) AS extension,
       count(*) AS "unique files",
       round(sum(copies)::double / count(*), 1) AS "copies per file",
       sum(copies) AS "total copies"
FROM google.github_repos.sample_contents
WHERE regexp_matches(sample_path, '\.[A-Za-z0-9_+]+$')
GROUP BY ALL
ORDER BY "unique files" DESC
LIMIT 16;

/* md
Rank individual filenames by total copies and familiar names lead the list: `Makefile` (3.17 million copies), `Kconfig` (1.54 million), `index.js`, `README.md`, `index.html`, `LICENSE`, and `package.json`. Sitting in third place is a surprise: **a single blob named `0020.png` accounts for 1,357,721 copies all by itself**.
*/
;

-- @top_filenames [Top 12 filenames by total copies in sample_contents]
-- bar { x: "filename", y: "copies", sort: "none" }
SELECT parse_filename(sample_path) AS filename,
       count(*) AS "unique blobs",
       sum(copies) AS copies,
       arg_max(sample_path, copies) AS "most copied path"
FROM google.github_repos.sample_contents
GROUP BY ALL
ORDER BY copies DESC
LIMIT 12;

/* md
## 2. Inside the most copied files on GitHub

That `0020.png` path (`mathjax/fonts/HTML-CSS/TeX/png/.../0020.png`) is a binary fallback image for the ASCII space character (`U+0020`) in MathJax's TeX font pack. Now filter to text files with at least 40,000 copies so the engine skips over 90% of the table's files and reads `content` directly.

**The most copied text file on GitHub is a 131-byte `403 Forbidden` placeholder (`application/index.html`, 297,844 copies)**, followed by a 33-byte Linux header (`#include <asm-generic/local64.h>`, 253,598 copies) and deeply nested copies of Node's `readable-stream` inside committed `node_modules` folders.
*/
;

-- @top_copies [Most copied text files (40,000+ copies), with opening text from content]
SELECT parse_filename(sample_path) AS filename,
       copies,
       format_bytes(size) AS size,
       replace(left(trim(content), 65), chr(10), ' ') AS preview,
       sample_repo_name AS "sample repo"
FROM google.github_repos.sample_contents
WHERE copies >= 40000 AND NOT "binary"
ORDER BY copies DESC
LIMIT 10;

/* md
## 3. How deep folders go, and the depth-11 cliff

Count slashes in each path to measure folder depth. Both unique files and total copies peak at **depth 3** and fall steadily toward zero. Then at **depth 11**, total copies suddenly jump back up to 7.5% of the entire table, even though unique files keep falling. That spike is the footprint of deeply nested MathJax font packs and committed `node_modules` trees.
*/
;

-- @depth [Share of unique blobs vs share of total copies by folder depth, 0 to 16]
-- line { x: "depth", y: ["unique files %", "total copies %"] }
WITH by_depth AS (
  SELECT len(sample_path) - len(replace(sample_path, '/', '')) AS depth,
         count(*) AS unique_files,
         sum(copies) AS total_copies
  FROM google.github_repos.sample_contents
  GROUP BY ALL
)
SELECT depth,
       round(100.0 * unique_files / sum(unique_files) OVER (), 2) AS "unique files %",
       round(100.0 * total_copies / sum(total_copies) OVER (), 2) AS "total copies %"
FROM by_depth
WHERE depth <= 16
ORDER BY depth;

/* md
## 4. How big source files are

Sample 3,000 files up to 20 KB across eight common extensions to compare their size distributions. **C files are the heaviest by a wide margin (median 4.6 KB, upper quartile 9.5 KB)**, ahead of Java (2.4 KB) and Go (2.3 KB), while JavaScript (1.6 KB) and JSON (1.0 KB) sit at the light end.
*/
;

-- @file_sizes [File sizes in KB by extension, 3,000 sampled files up to 20 KB]
-- box { x: "extension", y: "kilobytes", showOutliers: false }
SELECT extension, round(size / 1024.0, 2) AS kilobytes
FROM (
  SELECT lower(regexp_extract(sample_path, '\.([A-Za-z0-9_+]+)$', 1)) AS extension, size
  FROM google.github_repos.sample_contents
  WHERE size BETWEEN 1 AND 20480
    AND regexp_matches(sample_path, '\.(c|h|js|py|java|go|md|json)$')
) USING SAMPLE reservoir(3000 ROWS) REPEATABLE (7);

/* md
## 5. Modes and symlinks across 73 million paths

Because `mode` and `symlink_target` are tiny compressed columns, scanning all **72,879,442 rows of `sample_files`** is still quick. **Regular files (`100644`) make up 94.4% of GitHub**, executables (`100755`) are 5.1%, symlinks (`120000`) are 0.4%, and git submodules (`160000`) are 16,812 entries. Fourteen files carry unusual modes (`100700`, `100600`, `100744`) that modern Git no longer writes.
*/
;

-- @modes [File modes across all 72.9 million paths in sample_files]
-- donut { x: "kind", y: "files" }
SELECT CASE to_base(mode, 8)
            WHEN '100644' THEN 'Regular file (100644)'
            WHEN '100755' THEN 'Executable (100755)'
            WHEN '120000' THEN 'Symlink (120000)'
            WHEN '160000' THEN 'Submodule (160000)'
            ELSE 'Non-standard (' || to_base(mode, 8) || ')' END AS kind,
       count(*) AS files
FROM google.github_repos.sample_files
GROUP BY ALL
ORDER BY files DESC;

/* md
Look at the 309,188 symlinks by what they point to. One shared test script (`../test_non_regression.sh`) leads, then icon themes (`media-optical.svg`, `x-office-document.svg`), macOS framework pointers (`A`, `Versions/Current/Headers`, `Versions/Current/Resources`), `busybox` multicall links, and Linux device-tree includes (`../../../../../include/dt-bindings`) dominate the top ten.
*/
;

-- @symlinks [Top 10 symlink targets across all 72.9 million paths in sample_files]
-- bar { x: "target", y: "symlinks", sort: "none" }
SELECT symlink_target AS target, count(*) AS symlinks
FROM google.github_repos.sample_files
WHERE symlink_target IS NOT NULL
GROUP BY ALL
ORDER BY symlinks DESC
LIMIT 10;

/* md
## 6. READMEs, tests, CI, and stars

Join `sample_contents` to `sample_repos` to see how project housekeeping relates to watcher counts (`watch_count`). **Repositories with a README, tests, and a CI config (`.travis.yml`, `circle.yml`, or `appveyor.yml`) in the sample average 107.5 stars, nearly triple the sample average of 37.4**. One caveat applies: each deduplicated blob records only one `sample_repo_name`, so larger repositories have more sampled rows and a higher chance of showing all three signals.
*/
;

-- @housekeeping [Average stars by sampled README, CI, and test presence vs overall average]
-- bullet { x: "signals", y: "average stars", target: "overall average", sort: "none" }
WITH per_repo AS (
  SELECT sample_repo_name AS repo_name,
         bool_or(lower(parse_filename(sample_path)) LIKE 'readme%') AS has_readme,
         bool_or(parse_filename(sample_path) IN ('.travis.yml', 'circle.yml', 'appveyor.yml'))
           AS has_ci,
         bool_or(lower(sample_path) LIKE '%test%') AS has_test
  FROM google.github_repos.sample_contents
  GROUP BY ALL
), scored AS (
  SELECT concat_ws(' + ',
           if(has_readme, 'README', NULL),
           if(has_ci, 'CI', NULL),
           if(has_test, 'Tests', NULL)) AS label,
         r.watch_count AS stars
  FROM google.github_repos.sample_repos r
  JOIN per_repo p USING (repo_name)
), overall AS (
  SELECT round(avg(stars), 1) AS overall_avg FROM scored
)
SELECT if(label = '', 'None in sample', label) AS signals,
       count(*) AS repositories,
       median(stars) AS "median stars",
       round(avg(stars), 1) AS "average stars",
       (SELECT overall_avg FROM overall) AS "overall average"
FROM scored
GROUP BY ALL
ORDER BY "average stars" DESC;

/* md
## 7. Tabs against spaces, read straight from the code

Filtering `sample_contents` to four specific repositories lets Parquet dictionary pruning skip most files and run regular expressions over real source text in seconds. The table holds only 14 to 48 text files from each, so read this as a sample: **WordPress (82.8% tabs) and Git (63.0% tabs) indent with tabs, while React (0% tabs, 89.6% spaces) and Flask (0% tabs, 85.7% spaces) stick strictly to spaces**.
*/
;

-- @tabs_spaces [Share of sampled text files indented with tabs vs spaces, in %]
-- bar { x: "repository", y: ["tabs %", "spaces %"], sort: "none", stacked: false }
SELECT sample_repo_name AS repository,
       count(*) AS files,
       round(100.0 * count(*) FILTER (regexp_matches(content, '(?m)^\t'))
         / count(*), 1) AS "tabs %",
       round(100.0 * count(*) FILTER (regexp_matches(content, '(?m)^  '))
         / count(*), 1) AS "spaces %"
FROM google.github_repos.sample_contents
WHERE sample_repo_name IN ('WordPress/WordPress', 'git/git',
                           'facebook/react', 'pallets/flask')
  AND NOT "binary" AND size BETWEEN 100 AND 100000
GROUP BY ALL
ORDER BY "tabs %" DESC;

/* md
## 8. Inspect a repository's source files

Pick a repository below to scan its sampled text files for indentation style, line counts, and `TODO` or `FIXME` notes directly inside `content`.
*/
;

/* input
name: repo
label: Repository
type: dropdown
options: [facebook/react, torvalds/linux, golang/go, git/git, WordPress/WordPress, pallets/flask, vuejs/vue]
default: facebook/react
*/
;

-- @repo_traits [Share of sampled text files in the chosen repository with each trait, in %]
-- bar { x: "trait", y: "percent", sort: "none" }
UNPIVOT (
  SELECT round(100.0 * count(*) FILTER (regexp_matches(content, '(?m)^\t'))
           / count(*), 1) AS "Leading tabs",
         round(100.0 * count(*) FILTER (regexp_matches(content, '(?m)^  '))
           / count(*), 1) AS "Leading spaces",
         round(100.0 * count(*) FILTER (regexp_matches(content, 'TODO'))
           / count(*), 1) AS "Has TODO",
         round(100.0 * count(*) FILTER (regexp_matches(content, 'FIXME'))
           / count(*), 1) AS "Has FIXME"
  FROM google.github_repos.sample_contents
  WHERE sample_repo_name = {{repo}} AND NOT "binary" AND size BETWEEN 100 AND 100000
) ON COLUMNS(*) INTO NAME trait VALUE percent;

-- @repo_files [Sampled text files in the chosen repository with most TODO/FIXME markers and lines]
SELECT sample_path AS path,
       format_bytes(size) AS size,
       len(content) - len(replace(content, chr(10), '')) + 1 AS lines,
       CASE WHEN regexp_matches(content, '(?m)^\t')
             AND regexp_matches(content, '(?m)^  ') THEN 'mixed'
            WHEN regexp_matches(content, '(?m)^\t') THEN 'tabs'
            WHEN regexp_matches(content, '(?m)^  ') THEN 'spaces'
            ELSE 'none' END AS indent,
       len(regexp_extract_all(content, 'TODO')) AS "TODO",
       len(regexp_extract_all(content, 'FIXME')) AS "FIXME"
FROM google.github_repos.sample_contents
WHERE sample_repo_name = {{repo}} AND NOT "binary"
ORDER BY ("TODO" + "FIXME") DESC, lines DESC
LIMIT 12;

/* md
**Try next:** switch the repository dropdown to `torvalds/linux` or `golang/go` to see tabs and `FIXME` vs `TODO` habits flip, or change `copies >= 40000` in `@top_copies` to inspect `LICENSE` files.

Data: [GitHub Public Dataset](https://cloud.google.com/blog/topics/public-datasets/github-on-bigquery-analyze-all-the-open-source-code), published as public Iceberg tables (`google.github_repos.sample_files`, `sample_contents`, and `sample_repos`).
*/
;
