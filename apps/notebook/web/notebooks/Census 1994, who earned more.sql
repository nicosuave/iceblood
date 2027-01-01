/* md
# Census 1994: who earned more

The 1994 US Current Population Survey recorded income and work details for **32,561 adults**, a classic benchmark for tabular machine learning. Each row carries age, education, occupation, marital status, weekly hours, capital gains, a survey weight (`functional_weight`), and whether the person earned **more than $50,000** that year.

Two quirks hide in the raw columns: every text value begins with a leading space (so `trim()` is needed everywhere), and missing entries are written as `?` rather than `NULL` in `workclass` (1,836 rows), `occupation` (1,843 rows) and `native_country` (583 rows). There are also 24 exact duplicate rows.
*/
;

-- @totals [The 1994 census sample in four numbers]
-- metric { y: ["people sampled", "over 50K %", "weighted %", "median hours"] }
SELECT count(*) AS "people sampled",
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %",
       round(100.0 * sum(if(trim(income_bracket) = '>50K', functional_weight, 0))
         / sum(functional_weight), 1) AS "weighted %",
       median(hours_per_week) AS "median hours"
FROM google.ml_datasets.census_adult_income;

/* md
## 1. Education climbs a steep staircase

Schooling is one of the cleanest signals in the table. **High school graduates cross $50,000 at 16.0%, Bachelor's holders at 41.5%, and professional-school or doctoral graduates above 73%.** Unweighted counts and `functional_weight`-weighted shares move almost in lockstep across every rung.
*/
;

-- @education [Share earning over $50K by education, unweighted vs weighted %]
-- bar { x: "education", y: ["unweighted %", "weighted %"], stacked: false, sort: "none" }
WITH grouped AS (
  SELECT CASE WHEN education_num <= 4 THEN 1
              WHEN education_num <= 8 THEN 2
              ELSE education_num - 6 END AS ord,
         CASE WHEN education_num <= 4 THEN 'Grade school'
              WHEN education_num <= 8 THEN 'Some HS'
              WHEN trim(education) = 'HS-grad' THEN 'HS grad'
              WHEN trim(education) = 'Some-college' THEN 'Some college'
              WHEN trim(education) = 'Assoc-voc' THEN 'Assoc voc'
              WHEN trim(education) = 'Assoc-acdm' THEN 'Assoc acdm'
              WHEN trim(education) = 'Prof-school' THEN 'Prof school'
              ELSE trim(education) END AS education,
         if(trim(income_bracket) = '>50K', 1.0, 0.0) AS over_50k,
         functional_weight AS w
  FROM google.ml_datasets.census_adult_income
)
SELECT education,
       round(100.0 * avg(over_50k), 1) AS "unweighted %",
       round(100.0 * sum(over_50k * w) / sum(w), 1) AS "weighted %"
FROM grouped
GROUP BY ord, education
ORDER BY ord;

/* md
## 2. Age, hours, and the 40-hour wall

Earnings rise steeply through people's twenties and thirties, **peaking in the 50 to 54 age band at 41.4%** before declining after 55. One quirk sits at the right edge: the survey top-coded older respondents at **90** (43 people sit at age 90, compared with just 8 people aged 85 to 89).
*/
;

-- @age_curve [Share earning over $50K by five-year age band, 85 and older together, %]
-- area { x: "age band", y: "over 50K %", xLabel: "Age (5-year band start)" }
SELECT least(age // 5 * 5, 85) AS "age band",
       count(*) AS people,
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %"
FROM google.ml_datasets.census_adult_income
GROUP BY ALL
ORDER BY "age band";

/* md
Weekly hours pile up on round numbers: **46.7% of the table (15,217 people) report exactly 40 hours**, and the column is capped at 99 (85 people). Higher earners tilt visibly past the 40-hour wall.
*/
;

-- @hours_hist [Distribution of weekly hours by income, 5,000 sampled rows]
-- histogram { x: "hours", color: "income", bins: 25 }
SELECT hours_per_week AS hours, trim(income_bracket) AS income
FROM google.ml_datasets.census_adult_income
USING SAMPLE reservoir(5000 ROWS) REPEATABLE (7);

/* md
Put age and weekly hours on one grid and the two effects compound. **Workers aged 45 to 54 putting in more than 45 hours a week cross $50,000 more than half the time (56.8% at 46 to 55 hours)**, while workers aged 17 to 24 stay below 6% at every schedule.
*/
;

-- @age_hours_heat [Share earning over $50K (%) by age and weekly hours]
-- heatmap { x: "hours", y: "age", value: "over 50K %" }
SELECT CASE WHEN hours_per_week < 35 THEN '1 <35h'
            WHEN hours_per_week = 40 THEN '3 40h'
            WHEN hours_per_week < 40 THEN '2 35-39h'
            WHEN hours_per_week <= 45 THEN '4 41-45h'
            WHEN hours_per_week <= 55 THEN '5 46-55h'
            ELSE '6 56h+' END AS hours,
       CASE WHEN age < 25 THEN '1 17-24'
            WHEN age < 35 THEN '2 25-34'
            WHEN age < 45 THEN '3 35-44'
            WHEN age < 55 THEN '4 45-54'
            WHEN age < 65 THEN '5 55-64'
            ELSE '6 65+' END AS age,
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %"
FROM google.ml_datasets.census_adult_income
GROUP BY ALL
ORDER BY age, hours;

/* md
## 3. Married people earn more

Few columns split income as sharply as marital status. **44.7% of people in a civilian marriage earn over $50,000**, compared with 10.4% of divorced adults and **4.6% of those never married**.
*/
;

-- @marital [Share earning over $50K by marital status, %]
-- bar { x: "marital status", y: "over 50K %", sort: "none", labels: "over 50K %" }
SELECT CASE trim(marital_status)
            WHEN 'Married-civ-spouse' THEN 'Married (civ)'
            WHEN 'Married-AF-spouse' THEN 'Married (AF)'
            WHEN 'Married-spouse-absent' THEN 'Spouse absent'
            WHEN 'Never-married' THEN 'Never married'
            ELSE trim(marital_status) END AS "marital status",
       count(*) AS people,
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %"
FROM google.ml_datasets.census_adult_income
GROUP BY ALL
ORDER BY "over 50K %" DESC;

/* md
Part of that gap is age in disguise. A ridgeline of ages shows that **never-married adults cluster sharply in their late teens and early twenties**, while married and divorced respondents sit squarely in their peak earning years.
*/
;

-- @marital_age [Age distribution by marital status, 5,000 sampled rows]
-- ridgeline { x: "age", color: "status", xLabel: "Age" }
SELECT age,
       CASE trim(marital_status)
            WHEN 'Married-civ-spouse' THEN 'Married'
            WHEN 'Never-married' THEN 'Never married'
            ELSE trim(marital_status) END AS status
FROM google.ml_datasets.census_adult_income
WHERE trim(marital_status) IN (
  'Married-civ-spouse', 'Never-married', 'Divorced', 'Widowed', 'Separated'
)
USING SAMPLE reservoir(5000 ROWS) REPEATABLE (7);

/* md
## 4. Finding a decision stump in SQL

Which single column would a decision tree split on first? Measure **information gain** (the reduction in binary Shannon entropy, in bits) across ten columns in one query using `UNPIVOT`. **Household `relationship` (0.1654 bits) and `marital_status` (0.1565 bits) outscore education (0.0936) and occupation (0.0929) by a wide margin.**
*/
;

-- @stump [Information gain of a one-column decision stump, in bits]
-- bar { x: "column", y: "info gain (bits)", sort: "none", labels: "info gain (bits)" }
WITH base AS (
  SELECT if(trim(income_bracket) = '>50K', 1, 0) AS y,
         trim(relationship) AS relationship,
         trim(marital_status) AS marital_status,
         trim(education) AS education,
         trim(occupation) AS occupation,
         trim(workclass) AS workclass,
         trim(sex) AS sex,
         CASE WHEN age < 30 THEN '17-29' WHEN age < 45 THEN '30-44'
              WHEN age < 60 THEN '45-59' ELSE '60+' END AS age_band,
         CASE WHEN hours_per_week < 35 THEN '<35' WHEN hours_per_week <= 40 THEN '35-40'
              WHEN hours_per_week <= 50 THEN '41-50' ELSE '51+' END AS hours_band,
         CASE WHEN capital_gain = 0 THEN '0' WHEN capital_gain < 5000 THEN '1-4999'
              ELSE '5000+' END AS cap_gain,
         CASE WHEN capital_loss = 0 THEN '0' ELSE '>0' END AS cap_loss
  FROM google.ml_datasets.census_adult_income
), unpiv AS (
  UNPIVOT base ON COLUMNS(* EXCLUDE (y)) INTO NAME col VALUE val
), counts AS (
  SELECT col, val, count(*) AS n, sum(y) AS pos,
         sum(count(*)) OVER (PARTITION BY col) AS total_n
  FROM unpiv
  GROUP BY col, val
), root AS (
  SELECT -p * log2(p) - (1 - p) * log2(1 - p) AS h0
  FROM (SELECT avg(y) AS p FROM base)
)
SELECT col AS "column",
       round(any_value(h0) - sum(
         (n::double / total_n) * (
           if(pos = 0, 0.0, -(pos::double / n) * log2(pos::double / n))
           + if(pos = n, 0.0, -((n - pos)::double / n) * log2((n - pos)::double / n))
         )
       ), 4) AS "info gain (bits)"
FROM counts CROSS JOIN root
GROUP BY col
ORDER BY "info gain (bits)" DESC;

/* md
## 5. Capital gains and the 99,999 cap

Over nine in ten people report zero capital gains. Among those who do report gains, the column is **top-coded at $99,999**: all **159 people at that cap earn over $50,000 (100.0%)**, and 89.8% of those between $5,000 and $99,998 do as well. Surprisingly, the 1,064 people with smaller gains ($1 to $4,999) cross $50,000 less often (17.0%) than those with zero (20.7%).
*/
;

-- @cap_gains [Share earning over $50K by capital gain bracket]
SELECT CASE WHEN capital_gain = 99999 THEN '99,999 (capped)'
            WHEN capital_gain >= 5000 THEN '5,000 to 99,998'
            WHEN capital_gain > 0 THEN '1 to 4,999'
            ELSE '0' END AS "capital gain",
       count(*) AS people,
       round(100.0 * count(*) / sum(count(*)) OVER (), 1) AS "share of table %",
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %"
FROM google.ml_datasets.census_adult_income
GROUP BY ALL
ORDER BY "over 50K %" DESC;

/* md
## 6. Equal education, equal hours, different shares

Comparing men and women across the full table mixes differences in schooling and weekly schedules. Even after holding both constant (restricted to full-time schedules of **40 to 45 hours a week** at the same degree), **a wide gap remains at every education level**: among Bachelor's graduates working 40 to 45 hours, 17.4% of women earn over $50,000 versus 49.9% of men.
*/
;

-- @pay_gap [Share earning over $50K (%) at 40 to 45 hours/week, by degree and sex]
-- bar { x: "education", y: ["Female", "Male"], stacked: false, sort: "none" }
SELECT trim(education) AS education,
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0))
         FILTER (trim(sex) = 'Female'), 1) AS "Female",
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0))
         FILTER (trim(sex) = 'Male'), 1) AS "Male"
FROM google.ml_datasets.census_adult_income
WHERE hours_per_week BETWEEN 40 AND 45
  AND education_num IN (9, 10, 13, 14, 15, 16)
GROUP BY education_num, trim(education)
ORDER BY education_num;

/* md
One compositional wrinkle sits underneath that chart. Split full-time Bachelor's graduates further by marital status and **the gap narrows sharply among married respondents (62.5% of women versus 68.4% of men)**, though the dataset contains almost nine times as many married men as married women in that slice (1,283 versus 144). The remaining gap reflects occupation mix, experience and other factors not captured by degree and hours alone.
*/
;

-- @gap_marital [Bachelors working 40 to 45 hours/week, by marital status and sex]
SELECT trim(marital_status) AS "marital status",
       trim(sex) AS sex,
       count(*) AS people,
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %"
FROM google.ml_datasets.census_adult_income
WHERE hours_per_week BETWEEN 40 AND 45
  AND trim(education) = 'Bachelors'
  AND trim(marital_status) IN ('Married-civ-spouse', 'Never-married', 'Divorced')
GROUP BY ALL
ORDER BY "marital status", sex;

/* md
## 7. Does sample weighting change the picture?

Each row's `functional_weight` varies by more than 120-fold (from 12,285 to 1,484,705), reflecting how many people a demographic profile represents in the census design. Overall, weighting moves the >$50K share by just 0.2 percentage points (24.1% to 23.9%). **Across workclasses, the largest shift is among incorporated self-employed workers** (55.7% unweighted versus 58.0% weighted), while rows with `?` workclass sit at 10.1% weighted; the 21 `Never-worked` and `Without-pay` rows all sit at 0% and are omitted below.
*/
;

-- @weighting [Share earning over $50K by workclass: weighted (bar) vs unweighted (line)]
-- bullet { x: "workclass", y: "weighted %", target: "unweighted %", sort: "none" }
SELECT CASE trim(workclass)
            WHEN '?' THEN 'Missing (?)'
            WHEN 'Self-emp-inc' THEN 'Self-emp (inc)'
            WHEN 'Self-emp-not-inc' THEN 'Self-emp (uninc)'
            ELSE trim(workclass) END AS workclass,
       round(100.0 * sum(if(trim(income_bracket) = '>50K', functional_weight, 0))
         / sum(functional_weight), 1) AS "weighted %",
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "unweighted %"
FROM google.ml_datasets.census_adult_income
WHERE trim(workclass) NOT IN ('Never-worked', 'Without-pay')
GROUP BY trim(workclass)
ORDER BY "weighted %" DESC;

/* md
## 8. Similar people in 1994

Choose an age, education level and weekly schedule below. Both cells match people in the 1994 census within five years of that age and five hours of that workweek, then report how many earned over $50,000 overall and by occupation.
*/
;

/* input
name: age
label: Age
type: slider
min: 20
max: 70
step: 5
default: 40
*/
;

/* input
name: education
label: Education
type: dropdown
options: [HS-grad, Some-college, Bachelors, Masters, Doctorate]
default: Bachelors
*/
;

/* input
name: hours
label: Weekly hours
type: slider
min: 20
max: 65
step: 5
default: 40
*/
;

-- @similar_summary [1994 census peers within 5 years of age and 5 hours/week]
-- metric { y: ["matching people", "over 50K %", "weighted %", "median age"] }
SELECT count(*) AS "matching people",
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %",
       round(100.0 * sum(if(trim(income_bracket) = '>50K', functional_weight, 0))
         / nullif(sum(functional_weight), 0), 1) AS "weighted %",
       median(age) AS "median age"
FROM google.ml_datasets.census_adult_income
WHERE age BETWEEN {{age}} - 5 AND {{age}} + 5
  AND trim(education) = {{education}}
  AND hours_per_week BETWEEN {{hours}} - 5 AND {{hours}} + 5;

-- @similar_by_occ [Top occupations among those similar people]
SELECT trim(occupation) AS occupation,
       count(*) AS people,
       round(100.0 * avg(if(trim(income_bracket) = '>50K', 1.0, 0.0)), 1) AS "over 50K %"
FROM google.ml_datasets.census_adult_income
WHERE age BETWEEN {{age}} - 5 AND {{age}} + 5
  AND trim(education) = {{education}}
  AND hours_per_week BETWEEN {{hours}} - 5 AND {{hours}} + 5
GROUP BY trim(occupation)
HAVING count(*) >= 10
ORDER BY "over 50K %" DESC
LIMIT 10;

/* md
**Try next:** widen the `age` or `hours` sliders to 50 and 55 in Chapter 8 to see how sharply the share climbs, or add `marital_status` as a second split in Chapter 4 to build a depth-two decision tree in SQL.

Data: 1994 US Current Population Survey (UCI Adult dataset, Barry Becker and Ronny Kohavi), published as an Iceberg table by Google.
*/
;
