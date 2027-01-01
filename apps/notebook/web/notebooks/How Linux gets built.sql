/* md
# How Linux gets built

This table holds **672,309 Git commits** up to June 2016: **602,604** from `torvalds/linux` (eleven years of kernel history starting in April 2005) and nearly 70,000 more from five major projects (`apple/swift`, `twbs/bootstrap`, `Microsoft/vscode`, `facebook/react`, and `tensorflow/tensorflow`).

Each row packs structured commit metadata: `author` and `committer` structs with time zone offsets, lists of `parent` hashes, `trailer` sign-off tags, and `difference` file lists. Run any cell with *Ctrl* or *Cmd* and *Enter*, or switch to **App** at the top.
*/
;

-- @totals [Eleven years of Linux commits in four numbers]
-- metric { y: ["commits", "merges", "max parents", "sign-offs"] }
SELECT count(*) AS commits,
       count(*) FILTER (len(parent) > 1) AS merges,
       max(len(parent)) AS "max parents",
       sum(len(list_filter(trailer, LAMBDA t: t.key = 'Signed-off-by'))) AS "sign-offs"
FROM google.github_repos.sample_commits
WHERE repo_name = 'torvalds/linux';

/* md
## 1. The nine-week heartbeat

Linux grew from a few hundred commits a week in 2005 to roughly 1,400 to 1,800 a week by 2014 and 2015. The sawtooth spikes across the decade are not random traffic: **Linux ships on a regular cadence of about nine to ten weeks**.
*/
;

-- @weekly [Linux commits per week by committer date, 2005 to June 2016]
-- line { x: "week", y: "commits" }
SELECT date_trunc('week', committer.date AT TIME ZONE 'UTC')::date AS week,
       count(*) AS commits
FROM google.github_repos.sample_commits
WHERE repo_name = 'torvalds/linux'
  AND committer.date >= TIMESTAMPTZ '2005-04-18 00:00:00+00'
  AND committer.date < TIMESTAMPTZ '2016-06-20 00:00:00+00'
GROUP BY ALL
ORDER BY week;

/* md
Filter to merge commits made by **Linus Torvalds** in 2015 and the release machine snaps into focus. **Five dark two-week bands light up the calendar** (February, April, late June, early September, and early November): those are the merge windows when Linus pulls subsystem trees, followed by seven to eight quieter weeks of bug fixes and release candidates.
*/
;

-- @merge_calendar [Daily merge commits by Linus Torvalds in 2015]
-- calendar-heatmap { x: "day", y: "merges", weekStart: "monday" }
SELECT (committer.date AT TIME ZONE 'UTC')::date AS day,
       count(*) AS merges
FROM google.github_repos.sample_commits
WHERE repo_name = 'torvalds/linux'
  AND committer.name = 'Linus Torvalds'
  AND len(parent) > 1
  AND committer.date >= TIMESTAMPTZ '2015-01-01 00:00:00+00'
  AND committer.date < TIMESTAMPTZ '2016-01-01 00:00:00+00'
GROUP BY ALL
ORDER BY day;

/* md
## 2. Where the commits come from

Every Git commit stores the author's UTC offset (`tz_offset`, in minutes). Plotting each project's share of commits by UTC offset maps where its team sits: **86.8% of `Microsoft/vscode` commits come from Central Europe (UTC+1 and UTC+2), while 73.3% of `facebook/react` commits come from the US West Coast (UTC-8 and UTC-7)**.

Linux stretches across the globe, led by Central Europe (30.0%) and the US West Coast (25.0%) alongside East Coast, China, Japan, and India. One anomaly jumps off the grid: **71.7% of `apple/swift` commits carry `UTC+0`**, which looks like an artifact of importing internal history before Swift was open-sourced in December 2015.
*/
;

-- @timezones [Share of commits by author UTC offset in hours, in %]
-- heatmap { x: "utc offset", y: "project", value: "percent" }
SELECT split_part(repo_name, '/', 2) AS project,
       round(author.tz_offset / 60.0, 0)::int AS "utc offset",
       round(100.0 * count(*) / sum(count(*)) OVER (PARTITION BY project), 1) AS percent
FROM google.github_repos.sample_commits
WHERE repo_name IN ('torvalds/linux', 'apple/swift', 'Microsoft/vscode', 'facebook/react')
  AND author.tz_offset BETWEEN -600 AND 720
GROUP BY ALL
ORDER BY project, "utc offset";

/* md
## 3. Chains of sign-offs and who builds the kernel

Every Linux patch travels up a hierarchy of maintainers, and each person who handles it appends a `Signed-off-by` trailer. Among non-merge Linux commits, **60.7% carry exactly two sign-offs (author and maintainer)**, 14.8% carry three, and the longest chain in the table reaches 24.
*/
;

-- @signoffs [Non-merge Linux commits by number of Signed-off-by trailers]
-- bar { x: "sign-offs", y: "commits", sort: "none" }
WITH counts AS (
  SELECT len(list_filter(trailer, LAMBDA t: t.key = 'Signed-off-by')) AS n
  FROM google.github_repos.sample_commits
  WHERE repo_name = 'torvalds/linux' AND len(parent) = 1
)
SELECT CASE WHEN n >= 6 THEN '6+' ELSE n::varchar END AS "sign-offs",
       count(*) AS commits,
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS percent,
       max(n) AS "max in group"
FROM counts
GROUP BY "sign-offs"
ORDER BY min(n);

/* md
Grouping `author.email` by corporate domain (excluding personal mail providers and shared community domains) shows which companies fund kernel engineering. **Intel (44,316 commits) and Red Hat (34,907) lead**, followed by SUSE (20,049), IBM (16,055), Linaro (13,555), Samsung (12,013), and TI (10,985).
*/
;

-- @companies [Top 12 corporate email domains in Linux commits]
-- bar { x: "company", y: "commits", sort: "none" }
WITH d AS (
  SELECT lower(split_part(author.email, '@', 2)) AS dom
  FROM google.github_repos.sample_commits
  WHERE repo_name = 'torvalds/linux'
), mapped AS (
  SELECT CASE WHEN dom = 'intel.com' OR dom LIKE '%.intel.com' THEN 'Intel'
              WHEN dom = 'redhat.com' THEN 'Red Hat'
              WHEN dom LIKE 'suse.%' OR dom LIKE '%.suse.%' THEN 'SUSE'
              WHEN dom = 'ibm.com' OR dom LIKE '%.ibm.com' THEN 'IBM'
              WHEN dom = 'linaro.org' THEN 'Linaro'
              WHEN dom = 'samsung.com' OR dom LIKE '%.samsung.com' THEN 'Samsung'
              WHEN dom = 'ti.com' OR dom LIKE '%.ti.com' THEN 'TI'
              WHEN dom = 'oracle.com' OR dom LIKE '%.oracle.com' THEN 'Oracle'
              WHEN dom = 'amd.com' OR dom LIKE '%.amd.com' THEN 'AMD'
              WHEN dom = 'freescale.com' THEN 'Freescale'
              WHEN dom = 'broadcom.com' THEN 'Broadcom'
              WHEN dom = 'google.com' THEN 'Google' END AS company
  FROM d
)
SELECT company, count(*) AS commits
FROM mapped
WHERE company IS NOT NULL
GROUP BY ALL
ORDER BY commits DESC;

/* md
## 4. Where the kernel changes

Looking at the top-level directory of the first changed file in each non-merge Linux commit from 2014 to early 2016 reveals where engineering effort goes. **More than half of all Linux commits land in `drivers/`**, followed by `arch/` for CPU and board support, while core subsystems like `fs/`, `net/`, and `sound/` make up much smaller slices.
*/
;

-- @folders [Linux non-merge commits per quarter by top-level directory, 2014 to Q1 2016]
-- area { x: "quarter", y: "commits", color: "folder" }
WITH base AS (
  SELECT date_trunc('quarter', committer.date AT TIME ZONE 'UTC')::date AS quarter,
         split_part(coalesce(difference[1].new_path, difference[1].old_path), '/', 1) AS dir
  FROM google.github_repos.sample_commits
  WHERE repo_name = 'torvalds/linux' AND len(parent) = 1 AND len(difference) > 0
    AND committer.date >= TIMESTAMPTZ '2014-01-01 00:00:00+00'
    AND committer.date < TIMESTAMPTZ '2016-04-01 00:00:00+00'
)
SELECT quarter,
       if(dir IN ('drivers', 'arch', 'fs', 'net', 'include', 'sound'),
          dir, 'other') AS folder,
       count(*) AS commits
FROM base
GROUP BY ALL
ORDER BY quarter, folder;

/* md
## 5. Six projects, six work habits

Compare all six repositories in the table side by side. **Bootstrap gets 28.7% of its commits on weekends compared to just 5.9% for VS Code**; React (33.4%) and Bootstrap (26.4%) rely heavily on merge commits from pull requests; **Swift reverts 2.4% of its commits, seven times Linux's 0.34% rate**; and only Linux uses octopus merges, peaking at 66 parents in a single commit.
*/
;

-- @projects [Work habits across all six projects in sample_commits]
SELECT repo_name AS project,
       count(*) AS commits,
       round(100.0 * count(*) FILTER (
         isodow((author.date AT TIME ZONE 'UTC') + to_minutes(author.tz_offset::int)) >= 6
       ) / count(*), 1) AS "weekend %",
       round(100.0 * count(*) FILTER (len(parent) > 1) / count(*), 1) AS "merge %",
       round(100.0 * count(*) FILTER (lower(subject) LIKE 'revert%')
         / count(*), 2) AS "revert %",
       max(len(parent)) AS "max parents"
FROM google.github_repos.sample_commits
GROUP BY ALL
ORDER BY commits DESC;

/* md
Commit message length separates the projects just as sharply. Sample up to 500 commits per repository (up to 1,500 characters) and plot the densities: **Linux messages form a broad hill centered in the hundreds of characters** because of detailed rationales and sign-off trailers, while VS Code, Bootstrap, React, and TensorFlow pile up in crisp one-line spikes under 100 characters.
*/
;

-- @msg_length [Commit message length in characters by project, up to 500 commits each]
-- ridgeline { x: "characters", color: "project", xLabel: "Characters" }
SELECT split_part(repo_name, '/', 2) AS project, length(message) AS characters
FROM google.github_repos.sample_commits
WHERE length(message) BETWEEN 1 AND 1500
QUALIFY row_number() OVER (PARTITION BY repo_name ORDER BY hash(author.time_sec)) <= 500;

/* md
## 6. Time travelers from broken clocks

Git trusts whatever clock sits on the author's laptop, while the committer timestamp records when the patch was applied. Linux's Git history starts in April 2005, yet **one commit is dated `1970-01-01` (the Unix epoch), twelve share the exact date `2002-04-09` despite being committed in 2006 to 2008, and three arrive from 2019, 2030, and 2037**.
*/
;

-- @clocks [Linux commits with author dates before 2004 or after 2016]
SELECT left(commit, 10) AS sha,
       (author.date AT TIME ZONE 'UTC')::date AS "author date",
       (committer.date AT TIME ZONE 'UTC')::date AS "committer date",
       left(subject, 70) AS subject
FROM google.github_repos.sample_commits
WHERE repo_name = 'torvalds/linux'
  AND (year(author.date AT TIME ZONE 'UTC') < 2004
       OR year(author.date AT TIME ZONE 'UTC') > 2016)
ORDER BY author.date;

/* md
## 7. Explore any project

Pick a repository below to inspect its local working clock (weekday by hour in each author's own time zone) and the most common opening verbs of its non-merge commit subjects.
*/
;

/* input
name: project
label: Project
type: dropdown
options: [torvalds/linux, apple/swift, twbs/bootstrap, Microsoft/vscode, facebook/react, tensorflow/tensorflow]
default: torvalds/linux
*/
;

-- @project_clock [Commits by local weekday and hour for the chosen project]
-- heatmap { x: "hour", y: "weekday", value: "commits" }
WITH local_t AS (
  SELECT (author.date AT TIME ZONE 'UTC') + to_minutes(author.tz_offset::int) AS ts
  FROM google.github_repos.sample_commits
  WHERE repo_name = {{project}} AND author.tz_offset BETWEEN -720 AND 840
)
SELECT hour(ts) AS hour,
       isodow(ts) || ' ' || dayname(ts) AS weekday,
       count(*) AS commits
FROM local_t
GROUP BY ALL
ORDER BY weekday, hour;

-- @project_words [Top 12 first words of non-merge commit subjects for the chosen project]
-- bar { x: "word", y: "commits", sort: "none" }
WITH words AS (
  SELECT lower(regexp_extract(
           regexp_replace(subject, '^([^:]{1,35}:\s*)+', ''),
           '^([A-Za-z'']+)', 1
         )) AS word
  FROM google.github_repos.sample_commits
  WHERE repo_name = {{project}} AND len(parent) = 1
)
SELECT word, count(*) AS commits
FROM words
WHERE length(word) >= 2
GROUP BY ALL
ORDER BY commits DESC
LIMIT 12;

/* md
**Try next:** switch the project dropdown to `Microsoft/vscode` to see a sharp European 9-to-6 workday, or to `twbs/bootstrap` to see weekend activity light up.

Data: [GitHub Public Dataset](https://cloud.google.com/blog/topics/public-datasets/github-on-bigquery-analyze-all-the-open-source-code), published as a public Iceberg table (`google.github_repos.sample_commits`).
*/
;
