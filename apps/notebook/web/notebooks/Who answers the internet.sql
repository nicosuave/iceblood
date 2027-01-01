/* md
# Who answers the internet

**18.7 million accounts** were created on Stack Overflow between July 2008 and September 2022. Yet three quarters of them still sit at the starting reputation of 1, and nine out of ten have never cast a single vote. The site runs on a tiny, persistent core.

Run any cell with *Ctrl* or *Cmd* and *Enter*, edit the SQL, or press **App** at the top to see the charts on their own.
*/
;

-- @totals [The Stack Overflow crowd in four numbers, 2008 to 2022]
-- metric { y: ["accounts", "at 1 rep %", "never voted %", "top reputation"] }
SELECT count(*) AS accounts,
       round(100.0 * count(*) FILTER (reputation = 1) / count(*), 1) AS "at 1 rep %",
       round(100.0 * count(*) FILTER (up_votes = 0 AND down_votes = 0)
         / count(*), 1) AS "never voted %",
       max(reputation) AS "top reputation"
FROM google.stackoverflow.users;

/* md
## 1. The steepest pyramid on the web

Sort all 18.7 million accounts from lowest reputation to highest and add up their share. The curve hugs the floor all the way past the 80th percentile: the **bottom 90% of users hold just 3.2%** of total reputation, while the **top 1% hold 74.2%**.
*/
;

-- @rep_lorenz [Lorenz curve of reputation across all 18.7 million accounts]
-- line { x: "user percentile", y: ["reputation share", "equal line"], yLabel: "% of reputation" }
WITH ranked AS (
  SELECT ntile(100) OVER (ORDER BY reputation) AS bucket, reputation
  FROM google.stackoverflow.users
), buckets AS (
  SELECT bucket, sum(reputation) AS rep
  FROM ranked
  GROUP BY bucket
)
SELECT 0 AS "user percentile", 0.0 AS "reputation share", 0.0 AS "equal line"
UNION ALL
SELECT bucket AS "user percentile",
       round(100.0 * sum(rep) OVER (ORDER BY bucket) / sum(rep) OVER (), 2)
         AS "reputation share",
       bucket * 1.0 AS "equal line"
FROM buckets
ORDER BY "user percentile";

/* md
Grouping accounts into reputation bands makes the inversion plain. Only **0.14% of accounts** (those with 10,000 reputation or more) hold **44.6%** of all points on the site, and the 100k+ group alone holds 13.0%, nearly seventeen times as much as the 76.5% of accounts sitting at reputation 1 combined.
*/
;

-- @rep_tiers [Share of accounts (%) vs share of reputation (%) by tier]
-- bar { x: "tier", y: ["accounts %", "reputation %"], sort: "none", stacked: false }
WITH tiers AS (
  SELECT
    CASE
      WHEN reputation = 1 THEN '1'
      WHEN reputation <= 10 THEN '2 to 10'
      WHEN reputation <= 99 THEN '11 to 99'
      WHEN reputation <= 999 THEN '100 to 999'
      WHEN reputation <= 9999 THEN '1k to 9.9k'
      WHEN reputation <= 99999 THEN '10k to 99.9k'
      ELSE '100k+'
    END AS tier,
    CASE
      WHEN reputation = 1 THEN 1
      WHEN reputation <= 10 THEN 2
      WHEN reputation <= 99 THEN 3
      WHEN reputation <= 999 THEN 4
      WHEN reputation <= 9999 THEN 5
      WHEN reputation <= 99999 THEN 6
      ELSE 7
    END AS ord,
    count(*) AS users,
    sum(reputation) AS rep
  FROM google.stackoverflow.users
  GROUP BY ALL
)
SELECT tier,
       round(100.0 * users / sum(users) OVER (), 2) AS "accounts %",
       round(100.0 * rep / sum(rep) OVER (), 2) AS "reputation %"
FROM tiers
ORDER BY ord;

/* md
## 2. How few people write half the answers

Reputation compounds over years, so look at a single year of work instead. In 2021, 473,090 accounts wrote 1.99 million attributed answers (excluding deleted accounts with no user ID). Just **13,207 users** (2.8% of those answerers) wrote **half of them**, and the single busiest user wrote **8,892 answers**, over 24 every day.
*/
;

-- @answer_share [How few users wrote each share of 2021 answers]
WITH by_user AS (
  SELECT owner_user_id, count(*) AS answers
  FROM google.stackoverflow.posts_answers
  WHERE creation_date >= '2021-01-01' AND creation_date < '2022-01-01'
    AND owner_user_id IS NOT NULL
  GROUP BY ALL
), ranked AS (
  SELECT answers,
         row_number() OVER (ORDER BY answers DESC) AS rk,
         sum(answers) OVER (ORDER BY answers DESC) AS cum_ans,
         sum(answers) OVER () AS total_ans,
         count(*) OVER () AS total_users
  FROM by_user
), thresholds(share, frac) AS (
  VALUES ('10% of answers', 0.10), ('25% of answers', 0.25),
         ('50% of answers', 0.50), ('75% of answers', 0.75)
)
SELECT t.share,
       min(r.rk) AS users,
       round(100.0 * min(r.rk) / max(r.total_users), 2) AS "% of answerers",
       arg_min(r.answers, r.rk) AS "min answers"
FROM thresholds t
JOIN ranked r ON r.cum_ans >= r.total_ans * t.frac
GROUP BY t.share, t.frac
ORDER BY t.frac;

/* md
The frequent helpers do not just write more: they also win the green checkmark far more often. In the first half of 2021, **nearly half** of answers from power contributors (100+ answers in six months) were accepted by the question asker, far above the overall average and more than double the rate of one-or-two-answer writers.
*/
;

-- @accepted_rate [Accepted-answer rate (%) by H1 2021 output vs overall average (mark)]
-- bullet { x: "tier", y: "accepted %", target: "all answers %", sort: "none" }
WITH a AS (
  SELECT id, parent_id, owner_user_id
  FROM google.stackoverflow.posts_answers
  WHERE creation_date >= '2021-01-01' AND creation_date < '2021-07-01'
    AND owner_user_id IS NOT NULL
), q AS (
  SELECT id, accepted_answer_id
  FROM google.stackoverflow.posts_questions
  WHERE creation_date >= '2020-12-01' AND creation_date < '2021-07-01'
), by_u AS (
  SELECT owner_user_id, count(*) AS n
  FROM a
  GROUP BY ALL
), joined AS (
  SELECT CASE
           WHEN u.n >= 100 THEN '100+ answers'
           WHEN u.n >= 10 THEN '10 to 99'
           WHEN u.n >= 3 THEN '3 to 9'
           ELSE '1 to 2'
         END AS tier,
         CASE
           WHEN u.n >= 100 THEN 1
           WHEN u.n >= 10 THEN 2
           WHEN u.n >= 3 THEN 3
           ELSE 4
         END AS ord,
         if(q.accepted_answer_id = a.id, 1, 0) AS accepted
  FROM a
  JOIN by_u u USING (owner_user_id)
  LEFT JOIN q ON a.parent_id = q.id
)
SELECT tier,
       round(100.0 * sum(accepted) / count(*), 1) AS "accepted %",
       round(100.0 * sum(sum(accepted)) OVER () / sum(count(*)) OVER (), 1)
         AS "all answers %"
FROM joined
GROUP BY tier, ord
ORDER BY ord;

/* md
## 3. Answers around the clock

Answers follow the sun around a 24-hour UTC clock. Across Q2 2022, volume peaks at **14:00 UTC** when Europe, India and the US East Coast overlap, and drops by nearly two thirds around **01:00 UTC**.
*/
;

-- @answer_clock [Answers by UTC hour of day, Q2 2022]
-- radial { x: "hour", y: "answers" }
SELECT hour(creation_date) AS hour, count(*) AS answers
FROM google.stackoverflow.posts_answers
WHERE creation_date >= '2022-04-01' AND creation_date < '2022-07-01'
GROUP BY ALL
ORDER BY hour;

/* md
## 4. Who signs up, and who stays

The table stores `users` in files grouped by reputation, so filtering `reputation >= 100` skips two thirds of the files and isolates the active accounts that earned votes or bounties beyond the silent majority. Monthly sign-ups in this group jumped right after launch in **September 2008** and peaked in **2013**. The tail in 2021 and 2022 falls partly because newer accounts have had less time to climb past 100 reputation.
*/
;

-- @signups [Monthly sign-ups of accounts reaching 100+ reputation, 2008 to 2022]
-- area { x: "month", y: "accounts" }
SELECT date_trunc('month', creation_date)::date AS month, count(*) AS accounts
FROM google.stackoverflow.users
WHERE reputation >= 100
GROUP BY ALL
ORDER BY month;

/* md
Once someone reaches 100 reputation, they tend to stay for years. Map each sign-up cohort by the year it was last seen and **the darkest column on the entire grid is 2022**: more than half (**54.3%**) of active accounts from 2008 were still logging in fourteen years later.
*/
;

-- @retention [Share (%) of each sign-up cohort (100+ rep) by last-seen year]
-- heatmap { x: "last seen", y: "joined", value: "percent" }
WITH grid AS (
  SELECT year(creation_date)::varchar AS joined,
         year(last_access_date)::varchar AS "last seen",
         count(*) AS users
  FROM google.stackoverflow.users
  WHERE reputation >= 100
  GROUP BY ALL
)
SELECT "last seen", joined,
       round(100.0 * users / sum(users) OVER (PARTITION BY joined), 1) AS percent
FROM grid
ORDER BY joined, "last seen";

/* md
## 5. Upvoters, downvoters and the server farm

Across the site, upvotes outnumber downvotes by roughly **7.6 to 1**. Among 2,500 sampled active voters who have cast at least 500 votes, almost everyone hugs the upvote axis, while a thin vertical sliver leans heavily toward downvotes.
*/
;

-- @voters_scatter [Upvotes vs downvotes for 2,500 sampled active voters (500+ votes)]
-- scatter { x: "upvotes", y: "downvotes", color: "lean" }
SELECT up_votes AS upvotes, down_votes AS downvotes,
       if(down_votes > up_votes, 'more downvotes', 'more upvotes') AS lean
FROM (
  SELECT up_votes, down_votes
  FROM google.stackoverflow.users
  WHERE reputation > 1 AND up_votes + down_votes >= 500
    AND up_votes <= 25000 AND down_votes <= 25000
) USING SAMPLE reservoir(2500 ROWS) REPEATABLE (7);

/* md
Look at the eight heaviest downvoters on the site (shown without usernames). Number one sits at reputation 1 with **1.45 million downvotes**, which is account `-1`, the automated Community account whose location reads "on the server farm". Below it sit human curators, including rank 4 with **120,222 downvotes** and only 1,386 upvotes (98.9% downvotes).
*/
;

-- @heavy_downvoters [Eight accounts with the most downvotes]
SELECT row_number() OVER (ORDER BY down_votes DESC) AS rank,
       reputation, up_votes AS upvotes, down_votes AS downvotes,
       round(100.0 * down_votes / nullif(up_votes + down_votes, 0), 1) AS "downvote %"
FROM google.stackoverflow.users
WHERE down_votes > 70000
ORDER BY down_votes DESC
LIMIT 8;

/* md
## 6. Where the developers live

Only about one in five accounts fills in a location, and it is free text. Merging English and local spellings (like `USA`, `United States` and state codes, or `Germany` with `Deutschland` and `Brazil` with `Brasil`) puts **India (695,082) and the United States (684,403) in a near tie** at the top, far ahead of the United Kingdom, Germany and Canada.
*/
;

-- @countries [Top twelve countries from user profiles, merged spellings]
-- bar { x: "country", y: "accounts", sort: "none" }
WITH raw AS (
  SELECT lower(trim(split_part(location, ',', -1))) AS tail
  FROM google.stackoverflow.users
  WHERE location IS NOT NULL AND trim(location) <> ''
), mapped AS (
  SELECT CASE
    WHEN tail IN ('usa', 'united states', 'us', 'u.s.a.', 'u.s.', 'united states of america',
                  'ca', 'ny', 'tx', 'wa', 'il', 'ma', 'fl', 'pa', 'va', 'ga', 'nc', 'nj',
                  'co', 'oh', 'mi', 'md', 'mn', 'az', 'or', 'ut', 'tn', 'mo', 'wi',
                  'california', 'new york', 'texas', 'florida', 'washington', 'illinois',
                  'san francisco', 'seattle', 'chicago', 'boston', 'austin', 'los angeles')
      THEN 'United States'
    WHEN tail IN ('india', 'bangalore', 'bengaluru', 'mumbai', 'delhi', 'hyderabad',
                  'pune', 'chennai', 'kolkata', 'new delhi', 'noida', 'ahmedabad')
      THEN 'India'
    WHEN tail IN ('uk', 'united kingdom', 'england', 'london', 'scotland', 'wales', 'gb')
      THEN 'United Kingdom'
    WHEN tail IN ('germany', 'deutschland', 'berlin', 'munich', 'hamburg')
      THEN 'Germany'
    WHEN tail IN ('canada', 'toronto', 'vancouver', 'montreal', 'ontario', 'qc', 'bc')
      THEN 'Canada'
    WHEN tail IN ('brazil', 'brasil', 'são paulo', 'rio de janeiro')
      THEN 'Brazil'
    WHEN tail IN ('france', 'paris') THEN 'France'
    WHEN tail IN ('china', '中国', 'beijing', 'shanghai') THEN 'China'
    WHEN tail IN ('pakistan', 'lahore', 'karachi', 'islamabad') THEN 'Pakistan'
    WHEN tail IN ('russia', 'россия', 'russian federation', 'moscow') THEN 'Russia'
    WHEN tail IN ('australia', 'sydney', 'melbourne') THEN 'Australia'
    WHEN tail IN ('indonesia', 'jakarta') THEN 'Indonesia'
    WHEN tail IN ('bangladesh', 'dhaka') THEN 'Bangladesh'
    WHEN tail IN ('turkey', 'türkiye', 'istanbul') THEN 'Turkey'
    WHEN tail IN ('poland', 'polska', 'warsaw') THEN 'Poland'
    ELSE NULL
  END AS country
  FROM raw
)
SELECT country, count(*) AS accounts
FROM mapped
WHERE country IS NOT NULL
GROUP BY ALL
ORDER BY accounts DESC
LIMIT 12;

/* md
## 7. Climb the reputation ladder

Use the selector below to move the reputation floor anywhere from 50 to 50,000. At 1,000 reputation, join years peak in **2011**. Raise the bar to 50,000 and the peak slides back to **2008 and 2009**, with almost nobody from the last five years: early answers keep earning passive upvotes for a decade.

The second chart compares upvotes cast by accounts that also downvote versus accounts that only upvote. The surprise is the direction: **downvoters are not stingy voters**. At 1,000+ reputation, accounts that cast downvotes also hand out far more upvotes than upvote-only accounts (median 171 versus 30 among voters with up to 2,000 upvotes).
*/
;

/* input
name: min_rep
label: Minimum reputation
type: dropdown
options: [50, 100, 500, 1000, 5000, 10000, 50000]
default: 1000
*/
;

-- @tier_cohorts [Join year of accounts with at least the chosen reputation]
-- bar { x: "joined", y: "accounts", sort: "none" }
SELECT year(creation_date)::varchar AS joined, count(*) AS accounts
FROM google.stackoverflow.users
WHERE reputation >= {{min_rep}}
GROUP BY ALL
ORDER BY joined;

-- @tier_voting [Upvotes cast (ECDF) by downvoter status, 3,000 sampled accounts at chosen rep]
-- ecdf { x: "upvotes", color: "voting", xLabel: "Upvotes cast (1 to 2,000)" }
SELECT up_votes AS upvotes,
       if(down_votes > 0, 'casts downvotes', 'upvotes only') AS voting
FROM (
  SELECT up_votes, down_votes
  FROM google.stackoverflow.users
  WHERE reputation >= {{min_rep}} AND up_votes BETWEEN 1 AND 2000
) USING SAMPLE reservoir(3000 ROWS) REPEATABLE (7);

/* md
**Try next:** set the minimum reputation to `50000` to see how early the highest-reputation group joined, or switch `2021` in the answer-share table to `2011` to see how concentrated answers were a decade earlier.

Data: [Stack Exchange Data Dump](https://archive.org/details/stackexchange), published as public Iceberg tables by Google (`stackoverflow.users`, `posts_answers`, and `posts_questions`, July 2008 to September 2022).
*/
;
