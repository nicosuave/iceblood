/* md
# The life of Stack Overflow

From July 31, 2008 to September 25, 2022, programmers asked **23 million questions** on Stack Overflow and wrote **34 million answers**. Fourteen percent of those questions never received a single reply, and seven percent ended with a negative score.

Run any cell with *Ctrl* or *Cmd* and *Enter*, edit the SQL, or press **App** at the top to read the charts without the code.
*/
;

-- @totals [Fourteen years in four numbers, 2008 to 2022]
-- metric { y: ["questions", "answers", "unanswered %", "negative score %"] }
WITH q AS (
  SELECT count(*) AS questions,
         round(100.0 * count(*) FILTER (answer_count = 0) / count(*), 1) AS "unanswered %",
         round(100.0 * count(*) FILTER (score < 0) / count(*), 1) AS "negative score %"
  FROM google.stackoverflow.posts_questions
), a AS (
  SELECT count(*) AS answers
  FROM google.stackoverflow.posts_answers
)
SELECT questions, answers, "unanswered %", "negative score %"
FROM q CROSS JOIN a;

/* md
To trace fourteen years quickly, the next chart samples the **first week of May** in every year from 2009 to 2022, skipping nine tenths of the data files. Volume climbed rapidly until 2015, drifted down through 2019, and spiked back to its highest May week in 2020.

Look closely at the unanswered band at the bottom. In May 2009 almost every question eventually got an answer, while in May 2022 **more than a third** still had none. Part of that gap is age: older questions had over a decade to attract a reply, whereas May 2022 had only four months before this snapshot ended on September 25, 2022.
*/
;

-- @by_year [Questions in the first week of May, 2009 to 2022]
-- area { x: "year", y: "questions", color: "status" }
SELECT date_trunc('year', creation_date)::date AS year,
       if(answer_count = 0, 'unanswered', 'answered') AS status,
       count(*) AS questions
FROM google.stackoverflow.posts_questions
WHERE (creation_date >= '2009-05-01' AND creation_date < '2009-05-08')
   OR (creation_date >= '2010-05-01' AND creation_date < '2010-05-08')
   OR (creation_date >= '2011-05-01' AND creation_date < '2011-05-08')
   OR (creation_date >= '2012-05-01' AND creation_date < '2012-05-08')
   OR (creation_date >= '2013-05-01' AND creation_date < '2013-05-08')
   OR (creation_date >= '2014-05-01' AND creation_date < '2014-05-08')
   OR (creation_date >= '2015-05-01' AND creation_date < '2015-05-08')
   OR (creation_date >= '2016-05-01' AND creation_date < '2016-05-08')
   OR (creation_date >= '2017-05-01' AND creation_date < '2017-05-08')
   OR (creation_date >= '2018-05-01' AND creation_date < '2018-05-08')
   OR (creation_date >= '2019-05-01' AND creation_date < '2019-05-08')
   OR (creation_date >= '2020-05-01' AND creation_date < '2020-05-08')
   OR (creation_date >= '2021-05-01' AND creation_date < '2021-05-08')
   OR (creation_date >= '2022-05-01' AND creation_date < '2022-05-08')
GROUP BY ALL
ORDER BY year, status;

/* md
## 1. Spring 2020 on a control chart

That 2020 bump looks even sharper day by day. A control chart flags weekdays that break out of their normal band. Questions dropped below the lower limit to **4,866 on Friday, March 13** as offices closed, then **broke above the upper limit in May**, peaking at **7,307 on May 13**.
*/
;

-- @lockdown_spring [Weekday questions per day, Feb to May 2020]
-- control { x: "day", y: "questions" }
SELECT creation_date::date AS day, count(*) AS questions
FROM google.stackoverflow.posts_questions
WHERE creation_date >= '2020-02-01' AND creation_date < '2020-06-01'
  AND isodow(creation_date) < 6
GROUP BY ALL
ORDER BY day;

/* md
## 2. Languages rising and falling

Each question carries up to five tags joined by `|`. Sampling the first week of May across eight years traces a generation of software history. **Python** climbed from under 4% of questions in 2009 to over 16% by 2021 and 2022, passing JavaScript along the way.

Meanwhile **jQuery** peaked near 7% in 2013 and fell below 1% by 2022, and **PHP** dropped from 8% in 2011 to under 3%. **R** grew steadily past 3%, and **Swift** jumped above 2% right after Apple released it in 2014.
*/
;

-- @languages [Share of questions (%) in the first week of May, 2009 to 2022]
-- line { x: "year", y: "percent", color: "tag", yLabel: "% of questions" }
WITH wide AS (
  SELECT date_trunc('year', creation_date)::date AS year,
         round(100.0 * count(*) FILTER (contains('|' || tags || '|', '|python|'))
           / count(*), 2) AS python,
         round(100.0 * count(*) FILTER (contains('|' || tags || '|', '|javascript|'))
           / count(*), 2) AS javascript,
         round(100.0 * count(*) FILTER (contains('|' || tags || '|', '|jquery|'))
           / count(*), 2) AS jquery,
         round(100.0 * count(*) FILTER (contains('|' || tags || '|', '|php|'))
           / count(*), 2) AS php,
         round(100.0 * count(*) FILTER (contains('|' || tags || '|', '|r|'))
           / count(*), 2) AS r,
         round(100.0 * count(*) FILTER (contains('|' || tags || '|', '|swift|'))
           / count(*), 2) AS swift
  FROM google.stackoverflow.posts_questions
  WHERE (creation_date >= '2009-05-01' AND creation_date < '2009-05-08')
     OR (creation_date >= '2011-05-01' AND creation_date < '2011-05-08')
     OR (creation_date >= '2013-05-01' AND creation_date < '2013-05-08')
     OR (creation_date >= '2015-05-01' AND creation_date < '2015-05-08')
     OR (creation_date >= '2017-05-01' AND creation_date < '2017-05-08')
     OR (creation_date >= '2019-05-01' AND creation_date < '2019-05-08')
     OR (creation_date >= '2021-05-01' AND creation_date < '2021-05-08')
     OR (creation_date >= '2022-05-01' AND creation_date < '2022-05-08')
  GROUP BY ALL
)
UNPIVOT wide ON python, javascript, jquery, php, r, swift
INTO NAME tag VALUE percent
ORDER BY year, tag;

/* md
## 3. The wait gets longer

Join questions to their earliest reply in `posts_answers` in the first half of May. In May 2009, half of those answered questions received their first reply in **under 10 minutes**. By May 2022 the median wait had stretched past **51 minutes**, and the 75th percentile had grown tenfold from 35 minutes to over six hours.

The `first_a >= q_dt` filter drops a handful of odd rows where an answer carries an earlier timestamp than its question, which can happen when old threads are merged.
*/
;

-- @wait_time [Minutes to first answer (median and IQR), first week of May, 2009 to 2022]
-- line { x: "year", y: "median", lower: "p25", upper: "p75", interval: "band", yLabel: "Minutes" }
WITH q AS (
  SELECT id, date_trunc('year', creation_date)::date AS year, creation_date AS q_dt
  FROM google.stackoverflow.posts_questions
  WHERE (creation_date >= '2009-05-01' AND creation_date < '2009-05-08')
     OR (creation_date >= '2012-05-01' AND creation_date < '2012-05-08')
     OR (creation_date >= '2015-05-01' AND creation_date < '2015-05-08')
     OR (creation_date >= '2018-05-01' AND creation_date < '2018-05-08')
     OR (creation_date >= '2020-05-01' AND creation_date < '2020-05-08')
     OR (creation_date >= '2022-05-01' AND creation_date < '2022-05-08')
), a AS (
  SELECT parent_id, min(creation_date) AS first_a
  FROM google.stackoverflow.posts_answers
  WHERE (creation_date >= '2009-05-01' AND creation_date < '2009-05-15')
     OR (creation_date >= '2012-05-01' AND creation_date < '2012-05-15')
     OR (creation_date >= '2015-05-01' AND creation_date < '2015-05-15')
     OR (creation_date >= '2018-05-01' AND creation_date < '2018-05-15')
     OR (creation_date >= '2020-05-01' AND creation_date < '2020-05-15')
     OR (creation_date >= '2022-05-01' AND creation_date < '2022-05-15')
  GROUP BY parent_id
), waits AS (
  SELECT q.year, date_diff('second', q.q_dt, a.first_a) / 60.0 AS mins
  FROM q JOIN a ON q.id = a.parent_id
  WHERE a.first_a >= q.q_dt
)
SELECT year,
       round(median(mins), 1) AS median,
       round(quantile_cont(mins, 0.25), 1) AS p25,
       round(quantile_cont(mins, 0.75), 1) AS p75
FROM waits
GROUP BY year
ORDER BY year;

/* md
Not every topic fares the same. Among the twelve busiest tags in Q2 2022, **pandas** and **R** led the board in accepted answers, while **Android** and **Node.js** trailed at the bottom with roughly half of Android questions left unanswered.
*/
;

-- @tag_answers [Accepted % (bar) vs answered % (mark), top 12 tags, Q2 2022]
-- bullet { x: "tag", y: "accepted %", target: "answered %", sort: "none" }
SELECT tag,
       round(100.0 * count(*) FILTER (accepted_answer_id IS NOT NULL)
         / count(*), 1) AS "accepted %",
       round(100.0 * count(*) FILTER (answer_count > 0) / count(*), 1) AS "answered %"
FROM google.stackoverflow.posts_questions,
     unnest(string_split(tags, '|')) AS t(tag)
WHERE creation_date >= '2022-04-01' AND creation_date < '2022-07-01'
GROUP BY tag
QUALIFY row_number() OVER (ORDER BY count(*) DESC) <= 12
ORDER BY "accepted %" DESC;

/* md
## 4. The office clock

Stack Overflow runs on a global workday. Plot Q2 2022 questions by weekday and UTC hour and **the darkest block lands at 13:00 to 15:00 UTC**, when Europe, India and the US East Coast are all at their desks. Saturday and Sunday fade to half the weekday pace.
*/
;

-- @week_clock [Questions by weekday and UTC hour, Q2 2022]
-- heatmap { x: "hour", y: "weekday", value: "questions" }
SELECT hour(creation_date) AS hour,
       isodow(creation_date) || ' ' || dayname(creation_date) AS weekday,
       count(*) AS questions
FROM google.stackoverflow.posts_questions
WHERE creation_date >= '2022-04-01' AND creation_date < '2022-07-01'
GROUP BY ALL
ORDER BY weekday, hour;

/* md
Zoom out to a full calendar year and the same workweek rhythm paints five dark stripes across every week. The single quietest day of 2021 was **Christmas Day** (2,190 questions), with summer weekends and New Year's Day (2,492) not far behind. Activity peaked in late October and mid-November at nearly 6,000 questions a day.
*/
;

-- @calendar_2021 [Questions per day, 2021]
-- calendar-heatmap { x: "day", y: "questions", weekStart: "monday" }
SELECT creation_date::date AS day, count(*) AS questions
FROM google.stackoverflow.posts_questions
WHERE creation_date >= '2021-01-01' AND creation_date < '2022-01-01'
GROUP BY ALL
ORDER BY day;

/* md
## 5. The questions everybody googles, and the ones nobody liked

No question on Stack Overflow has been opened more often than **"How do I undo the most recent local commits in Git?"**, with 11.6 million views since 2009. In fact, **four of the top ten** most viewed questions on the entire site are about rescuing yourself from Git.
*/
;

-- @most_viewed [Ten most viewed questions of all time]
SELECT creation_date::date AS asked,
       round(view_count / 1e6, 2) AS "views (M)",
       score, answer_count AS answers, title
FROM google.stackoverflow.posts_questions
WHERE view_count > 6500000
ORDER BY view_count DESC
LIMIT 10;

/* md
Views and score do not always move together. In the table above, the HTML button question drew 8.78 million views for 2,488 points, while the top Git question drew 11.65 million views for **24,809 points**, nearly ten times the score for a third more views. Plotting 1,500 sampled questions above a million views shows that wide fan: **practical lookups pile up views, while conceptual or tricky questions earn outsized scores**.
*/
;

-- @views_vs_score [Views vs score for 1,500 sampled questions with 1M+ views]
-- scatter { x: "views (M)", y: "score", color: "answers" }
SELECT round(view_count / 1e6, 2) AS "views (M)", score,
       CASE
         WHEN answer_count >= 50 THEN '50+ answers'
         WHEN answer_count >= 15 THEN '15 to 49'
         ELSE 'under 15'
       END AS answers
FROM (
  SELECT view_count, score, answer_count
  FROM google.stackoverflow.posts_questions
  WHERE view_count >= 1000000
) USING SAMPLE reservoir(1500 ROWS) REPEATABLE (7);

/* md
At the bottom of the score scale sits a very different hall of fame. The most downvoted question on the site asks **"How to send 100,000 emails weekly?"** at **-146**, and still drew 163,079 views and three answers. Not far behind sit duplicate JSON keys in C# (-138) and stripping inline CSS styles with a regular expression (-88).
*/
;

-- @most_downvoted [Eight most downvoted questions of all time]
SELECT creation_date::date AS asked, score, view_count AS views,
       answer_count AS answers, title
FROM google.stackoverflow.posts_questions
WHERE score <= -55
ORDER BY score ASC
LIMIT 8;

/* md
## 6. How titles are written

Stack Overflow caps titles at 150 characters, and half of them land between about **45 and 75 characters**. Split June 2022 questions by whether the title starts with "How" and **the two shapes separate slightly**: "How to" and "How do" titles run a little longer than bare error messages and statements.
*/
;

-- @title_length [Title length in characters (probability), 5,000 sampled, June 2022]
-- histogram { x: "characters", color: "phrasing", bins: 25, normalization: "probability", xLabel: "Characters in title" }
SELECT length(title) AS characters,
       if(lower(title) LIKE 'how %', 'starts with How', 'other title') AS phrasing
FROM (
  SELECT title
  FROM google.stackoverflow.posts_questions
  WHERE creation_date >= '2022-06-01' AND creation_date < '2022-07-01'
) USING SAMPLE reservoir(5000 ROWS) REPEATABLE (7);

/* md
## 7. Follow a tag

Pick any tag below to trace its share of Stack Overflow over fourteen years and see which companion tags appear beside it most often in June 2022. Try **jquery** to watch a steep climb and fall, **swift** to see a 2014 launch, or **python** to see data science take over its companion list.
*/
;

/* input
name: tag
label: Tag
type: dropdown
options: [python, javascript, jquery, swift, r, sql, rust, typescript, git, docker, pandas, reactjs]
default: python
*/
;

-- @tag_history [Share of questions (%) for the chosen tag, May week 1, 2009 to 2022]
-- line { x: "year", y: "percent", yLabel: "% of questions" }
SELECT date_trunc('year', creation_date)::date AS year,
       round(100.0 * count(*) FILTER (contains('|' || tags || '|', '|' || {{tag}} || '|'))
         / count(*), 2) AS percent
FROM google.stackoverflow.posts_questions
WHERE (creation_date >= '2009-05-01' AND creation_date < '2009-05-08')
   OR (creation_date >= '2011-05-01' AND creation_date < '2011-05-08')
   OR (creation_date >= '2013-05-01' AND creation_date < '2013-05-08')
   OR (creation_date >= '2015-05-01' AND creation_date < '2015-05-08')
   OR (creation_date >= '2017-05-01' AND creation_date < '2017-05-08')
   OR (creation_date >= '2019-05-01' AND creation_date < '2019-05-08')
   OR (creation_date >= '2021-05-01' AND creation_date < '2021-05-08')
   OR (creation_date >= '2022-05-01' AND creation_date < '2022-05-08')
GROUP BY ALL
ORDER BY year;

-- @tag_companions [Top ten tags paired with the chosen tag, June 2022]
-- bar { x: "companion", y: "questions", sort: "none" }
SELECT companion, count(*) AS questions
FROM google.stackoverflow.posts_questions,
     unnest(string_split(tags, '|')) AS t(companion)
WHERE creation_date >= '2022-06-01' AND creation_date < '2022-07-01'
  AND contains('|' || tags || '|', '|' || {{tag}} || '|')
  AND companion <> {{tag}}
GROUP BY ALL
ORDER BY questions DESC
LIMIT 10;

/* md
**Try next:** switch the tag dropdown to `jquery`, `rust`, or `git`, or change `2021-01-01` in the calendar heatmap to `2020-01-01` to see the spring lockdown across the whole year.

Data: [Stack Exchange Data Dump](https://archive.org/details/stackexchange), published as public Iceberg tables by Google (`stackoverflow.posts_questions` and `posts_answers`, July 2008 to September 2022).
*/
;
