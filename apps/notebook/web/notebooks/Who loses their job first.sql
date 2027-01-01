/* md
# Who loses their job first

Every month since January 1948, the Bureau of Labor Statistics has surveyed US households for the Current Population Survey. This table holds **7.48 million rows** across **52,626 series**, running from 1940 to June 2021.

Two details matter before reading the numbers. Rows from 1940 to 1947 are annual averages (`period = 'A01'`) for ages 14 and over, while the modern monthly series (`M01` to `M12`) for ages 16 and over start in January 1948. The table also mixes in yearly averages (`M13`) and quarterly rows (`Q01` to `Q04`), so every monthly chart below filters to `M01` through `M12`.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @headline [US monthly unemployment rate, January 1948 to June 2021]
-- metric { y: ["months", "lowest %", "highest %", "June 2021 %"] }
SELECT count(*) AS months,
       round(min(value), 1) AS "lowest %",
       round(max(value), 1) AS "highest %",
       round(arg_max(value, date), 1) AS "June 2021 %"
FROM google.bls.unemployment_cps
WHERE series_id = 'LNS14000000' AND period BETWEEN 'M01' AND 'M12';

-- @history [Seasonally adjusted US unemployment rate in %, 1948 to June 2021]
-- area { x: "month", y: "unemployment %", references: [{ axis: "y", value: 10.8, label: "1982 peak" }] }
SELECT date AS month, value AS "unemployment %"
FROM google.bls.unemployment_cps
WHERE series_id = 'LNS14000000' AND period BETWEEN 'M01' AND 'M12'
ORDER BY month;

/* md
Across 882 months of data, the rate bottomed at **2.5% in May and June 1953** and stayed below 11% through ten recessions, peaking at **10.8% in late 1982** and **10.0% in October 2009**. Then **April 2020 hit 14.8%**, towering over every postwar downturn before falling back to 5.9% by June 2021.

## 1. Every recession since 1948, and the one too fast to catch

`MATCH_RECOGNIZE` scans the monthly series for stretches where unemployment rose or held steady for at least four consecutive months and climbed at least one percentage point. It finds **every postwar recession from 1948 through the 18-month climb of 2008 to 2009**, and misses 2020 completely: the pandemic surge lasted just two months, from 3.5% in February to 14.8% in April.
*/
;

-- @streaks [Rising unemployment streaks of 4+ months and 1+ point, 1948 to 2021]
WITH u AS (
  SELECT date AS month, value AS rate
  FROM google.bls.unemployment_cps
  WHERE series_id = 'LNS14000000' AND period BETWEEN 'M01' AND 'M12'
)
SELECT start_m AS "from", end_m AS "to", months_up AS "months",
       start_rate AS "start %", end_rate AS "peak %", jump AS "rise pts"
FROM u MATCH_RECOGNIZE (
  ORDER BY month
  MEASURES first(month) AS start_m, last(month) AS end_m,
           first(rate) AS start_rate, last(rate) AS end_rate,
           count(*) - 1 AS months_up,
           round(last(rate) - first(rate), 1) AS jump
  PATTERN (base up{4,})
  DEFINE up AS rate >= prev(rate)
)
WHERE jump >= 1.0
ORDER BY start_m;

/* md
A control chart of month-to-month changes since 2000 puts April 2020 in perspective. In ordinary recessions, unemployment inches up by 0.1 to 0.5 points a month. **April 2020 jumped 10.4 points in a single month**, blasting far past the three-sigma control limits, followed by sharp rebounds of **-1.5 points in May and -2.2 points in June**.
*/
;

-- @april_outlier [Month-to-month change in unemployment rate, 2000 to June 2021]
-- control { x: "month", y: "change pts" }
WITH m AS (
  SELECT date AS month,
         round(value - lag(value) OVER (ORDER BY date), 1) AS chg
  FROM google.bls.unemployment_cps
  WHERE series_id = 'LNS14000000' AND period BETWEEN 'M01' AND 'M12'
    AND year >= 1999
)
SELECT month, chg AS "change pts"
FROM m
WHERE month >= DATE '2000-01-01'
ORDER BY month;

/* md
## 2. How fast each recession healed

Align five major recessions at their peak month and trace the next three years. **The 2020 shock fell back faster than any downturn since 1948**, dropping from 14.8% to 5.9% in 14 months. By contrast, **the 2009 peak crawled down slowly**, sitting at 9.3% after 14 months and still at 7.8% three years after its high, while 1982 fell from 10.8% to 7.0% and 1975 from 9.0% to 6.0%.
*/
;

-- @recovery [Unemployment rate in the 36 months after five recession peaks]
-- line { x: "months after peak", y: "unemployment %", color: "peak" }
WITH u AS (
  SELECT date AS month, value AS rate
  FROM google.bls.unemployment_cps
  WHERE series_id = 'LNS14000000' AND period BETWEEN 'M01' AND 'M12'
), peaks(peak, peak_m) AS (
  VALUES ('1975', DATE '1975-05-01'),
         ('1982', DATE '1982-11-01'),
         ('1992', DATE '1992-06-01'),
         ('2009', DATE '2009-10-01'),
         ('2020', DATE '2020-04-01')
)
SELECT date_diff('month', p.peak_m, u.month) AS "months after peak",
       p.peak, u.rate AS "unemployment %"
FROM peaks p
JOIN u ON u.month BETWEEN p.peak_m AND p.peak_m + INTERVAL 36 MONTHS
ORDER BY p.peak, "months after peak";

/* md
## 3. Men and women in 2008 and in 2020

Not every recession hits the same parts of the economy. In 2009, losses centered on construction and manufacturing, pushing **men's unemployment to 11.1% in October 2009 against 8.7% for women** (a peak gap of 2.6 points in May 2009 and January 2010). In April 2020 the pattern reversed: shutdowns in hospitality, retail, and personal services pushed **women to 16.1% against 13.6% for men**, a 2.5-point gap in the opposite direction.
*/
;

-- @men_women [Seasonally adjusted unemployment rate for men and women, 2007 to 2021]
-- line { x: "month", y: "unemployment %", color: "sex" }
SELECT date AS month,
       if(series_id = 'LNS14000001', 'Men', 'Women') AS sex,
       value AS "unemployment %"
FROM google.bls.unemployment_cps
WHERE series_id IN ('LNS14000001', 'LNS14000002')
  AND period BETWEEN 'M01' AND 'M12' AND year >= 2007
ORDER BY sex, month;

/* md
## 4. First out the door: age, education, and occupation

Across 73 years of monthly data, unemployment follows a steep age ladder. **Teenagers (16 to 19) have a long-run median rate of 16.1% and young adults (20 to 24) 9.1%, compared with 3.6% for workers 45 and older.** Every group shows April 2020 as an extreme outlier, and that month broke the usual order: workers 55 and older jumped to 13.6%, higher than both 35 to 44 (11.5%) and 45 to 54 (12.3%).
*/
;

-- @by_age [Distribution of monthly unemployment rates by age, 1948 to 2021]
-- box { x: "age group", y: "unemployment %", orientation: "horizontal" }
SELECT CASE series_id
         WHEN 'LNS14000012' THEN '16-19'
         WHEN 'LNS14000036' THEN '20-24'
         WHEN 'LNS14000089' THEN '25-34'
         WHEN 'LNS14000091' THEN '35-44'
         WHEN 'LNS14000093' THEN '45-54'
         WHEN 'LNS14024230' THEN '55+'
       END AS "age group",
       value AS "unemployment %"
FROM google.bls.unemployment_cps
WHERE series_id IN (
  'LNS14000012', 'LNS14000036', 'LNS14000089',
  'LNS14000091', 'LNS14000093', 'LNS14024230'
) AND period BETWEEN 'M01' AND 'M12'
ORDER BY "age group";

/* md
The education series begin in 1992 for workers 25 and older. **Across three recessions, the four bands expand and shrink together and almost never cross.** In April 2020, unemployment reached 21.0% for workers without a high school diploma and 17.3% for high school graduates, compared with 8.4% for those with a bachelor's degree or higher.
*/
;

-- @by_education [Unemployment rate by education, ages 25+, 1992 to 2021]
-- line { x: "month", y: "unemployment %", color: "education" }
SELECT date AS month,
       CASE series_id
         WHEN 'LNS14027659' THEN 'Less than high school'
         WHEN 'LNS14027660' THEN 'High school'
         WHEN 'LNS14027689' THEN 'Some college'
         WHEN 'LNS14027662' THEN 'Bachelor''s or higher'
       END AS education,
       value AS "unemployment %"
FROM google.bls.unemployment_cps
WHERE series_id IN (
  'LNS14027659', 'LNS14027660', 'LNS14027689', 'LNS14027662'
) AND period BETWEEN 'M01' AND 'M12'
ORDER BY education, month;

/* md
Occupation data shows why 2020 split the labor market so sharply. These occupation series are unadjusted; comparing April 2020 bars against February 2020 target lines separates in-person work from desk work. **Food preparation hit 41.8% (from 5.8%) and personal care hit 39.3% (from 3.0%), while computer and math roles rose only to 4.3% and legal to 3.7%.**
*/
;

-- @by_occupation [Unadjusted unemployment by occupation: April 2020 vs February 2020]
-- bullet { x: "occupation", y: "April 2020 %", target: "February 2020 %", sort: "none" }
SELECT CASE series_id
         WHEN 'LNU04034031' THEN 'Food prep & serving'
         WHEN 'LNU04034033' THEN 'Personal care'
         WHEN 'LNU04034032' THEN 'Cleaning & grounds'
         WHEN 'LNU04032224' THEN 'Construction'
         WHEN 'LNU04032227' THEN 'Production'
         WHEN 'LNU04034027' THEN 'Arts & media'
         WHEN 'LNU04032220' THEN 'Sales'
         WHEN 'LNU04034026' THEN 'Education & library'
         WHEN 'LNU04032221' THEN 'Office & admin'
         WHEN 'LNU04034028' THEN 'Healthcare technical'
         WHEN 'LNU04034021' THEN 'Computer & math'
         WHEN 'LNU04034025' THEN 'Legal'
       END AS occupation,
       max(value) FILTER (period = 'M04') AS "April 2020 %",
       max(value) FILTER (period = 'M02') AS "February 2020 %"
FROM google.bls.unemployment_cps
WHERE year = 2020 AND period IN ('M02', 'M04')
  AND series_id IN (
    'LNU04034031', 'LNU04034033', 'LNU04034032', 'LNU04032224',
    'LNU04032227', 'LNU04034027', 'LNU04032220', 'LNU04034026',
    'LNU04032221', 'LNU04034028', 'LNU04034021', 'LNU04034025'
  )
GROUP BY ALL
ORDER BY "April 2020 %" DESC;

/* md
## 5. Teenagers' summer jobs

Seasonal adjustment smooths away the school calendar. Look at the unadjusted labor force participation rate for 16-to-19-year-olds and **two bright vertical stripes jump out every June and July**, lifting teen participation by 12 points from April to July (49.5% to 61.8% in 2000, and 31.7% to 44.3% in 2019). Reading down the rows reveals a second shift: July teen participation dropped from 61.8% in 2000 to 40.0% in 2020.
*/
;

-- @teen_summer [Unadjusted teen (16-19) labor force participation %, 2000 to 2020]
-- heatmap { x: "month", y: "year", value: "participation %" }
SELECT year::varchar AS year,
       strftime(date, '%m %b') AS month,
       value AS "participation %"
FROM google.bls.unemployment_cps
WHERE series_id = 'LNU01300012' AND period BETWEEN 'M01' AND 'M12'
  AND year BETWEEN 2000 AND 2020
ORDER BY year, month;

/* md
## 6. Seventy years of women entering the workforce

Beyond recessions, the largest change in the whole table is who works. In January 1948, **32.0% of women (16+) and 33.5% of prime-age women (25 to 54)** were in the labor force, compared with 86.7% and 96.7% of men. **Women's participation climbed steadily for five decades to peak in April 2000 at 60.3% overall (77.3% for ages 25 to 54)**, while men's gradually drifted lower.
*/
;

-- @participation [Labor force participation rate by sex and age, 1948 to 2021]
-- line { x: "month", y: "participation %", color: "cohort" }
SELECT date AS month,
       CASE series_id
         WHEN 'LNS11300061' THEN 'Men 25-54'
         WHEN 'LNS11300001' THEN 'Men 16+'
         WHEN 'LNS11300062' THEN 'Women 25-54'
         WHEN 'LNS11300002' THEN 'Women 16+'
       END AS cohort,
       value AS "participation %"
FROM google.bls.unemployment_cps
WHERE series_id IN ('LNS11300001', 'LNS11300002', 'LNS11300061', 'LNS11300062')
  AND period BETWEEN 'M01' AND 'M12'
ORDER BY cohort, month;

/* md
## 7. How long people stay out of work

Splitting the unemployed by how many weeks they have been looking shows two very different crises. After 2008, long-term unemployment built slowly until **45.5% of unemployed people had been out of work 27 weeks or longer in April 2010**. In 2020, a wave rolled straight across all four bands: **62.0% under 5 weeks in April, 70.9% at 5 to 14 weeks in May, 47.9% at 15 to 26 weeks in August, and 43.4% at 27 weeks or longer by March 2021**.
*/
;

-- @duration [Share of unemployed by weeks without work in %, 2007 to June 2021]
-- area { x: "month", y: "share %", color: "duration" }
SELECT date AS month,
       CASE series_id
         WHEN 'LNS13008397' THEN '1 Under 5 weeks'
         WHEN 'LNS13025701' THEN '2 5-14 weeks'
         WHEN 'LNS13025702' THEN '3 15-26 weeks'
         WHEN 'LNS13025703' THEN '4 27+ weeks'
       END AS duration,
       value AS "share %"
FROM google.bls.unemployment_cps
WHERE series_id IN ('LNS13008397', 'LNS13025701', 'LNS13025702', 'LNS13025703')
  AND period BETWEEN 'M01' AND 'M12' AND year >= 2007
ORDER BY duration, month;

/* md
## 8. Pick a group

Choose a group below to see its unemployment rate for every month from January 1948 to June 2021, and how those months are distributed.
*/
;

/* input
name: who
label: Who
type: dropdown
options: [Everyone, Men, Women, Ages 16 to 19, Ages 20 to 24, Ages 25 to 34, Ages 35 to 44, Ages 45 to 54, Ages 55 and older]
default: Ages 20 to 24
*/
;

-- @pick_series [Unemployment rate of the chosen group in %, 1948 to June 2021]
-- line { x: "month", y: "unemployment %" }
SELECT date AS month, value AS "unemployment %"
FROM google.bls.unemployment_cps
WHERE series_id = CASE {{who}}
    WHEN 'Everyone' THEN 'LNS14000000'
    WHEN 'Men' THEN 'LNS14000001'
    WHEN 'Women' THEN 'LNS14000002'
    WHEN 'Ages 16 to 19' THEN 'LNS14000012'
    WHEN 'Ages 20 to 24' THEN 'LNS14000036'
    WHEN 'Ages 25 to 34' THEN 'LNS14000089'
    WHEN 'Ages 35 to 44' THEN 'LNS14000091'
    WHEN 'Ages 45 to 54' THEN 'LNS14000093'
    WHEN 'Ages 55 and older' THEN 'LNS14024230'
  END
  AND period BETWEEN 'M01' AND 'M12'
ORDER BY month;

-- @pick_dist [How often the chosen group had each unemployment rate, months]
-- histogram { x: "unemployment %", bins: 25 }
SELECT value AS "unemployment %"
FROM google.bls.unemployment_cps
WHERE series_id = CASE {{who}}
    WHEN 'Everyone' THEN 'LNS14000000'
    WHEN 'Men' THEN 'LNS14000001'
    WHEN 'Women' THEN 'LNS14000002'
    WHEN 'Ages 16 to 19' THEN 'LNS14000012'
    WHEN 'Ages 20 to 24' THEN 'LNS14000036'
    WHEN 'Ages 25 to 34' THEN 'LNS14000089'
    WHEN 'Ages 35 to 44' THEN 'LNS14000091'
    WHEN 'Ages 45 to 54' THEN 'LNS14000093'
    WHEN 'Ages 55 and older' THEN 'LNS14024230'
  END
  AND period BETWEEN 'M01' AND 'M12';

/* md
**Try next:** switch the dropdown to `Ages 16 to 19` or `Ages 55 and older`, or change `year >= 2007` to `year >= 1948` in the duration chart to compare 2010 and 2021 with the 1980s.

Data: [U.S. Bureau of Labor Statistics Current Population Survey](https://www.bls.gov/cps/), published as an Iceberg table by Google.
*/
;
