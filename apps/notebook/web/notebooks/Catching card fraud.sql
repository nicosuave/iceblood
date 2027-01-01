/* md
# Catching card fraud

Over 48 hours in September 2013, European cardholders made **284,807 credit card payments**. Only **492 of them were fraudulent**, or 0.173%. Each row gives the elapsed seconds (`Time`), the payment `Amount`, the `Class` label (1 for fraud), and 28 anonymous principal components (`V1` through `V28`).

Extreme class imbalance breaks naive intuition: a classifier that flags nothing at all is **99.83% accurate** and misses every single theft. Here we find what separates the 492 frauds, build a three-column score by hand in SQL, and trace its precision, recall and cost across every threshold.
*/
;

-- @totals [Two days of card payments in five numbers]
-- metric { y: ["payments", "frauds", "fraud rate %", "naive accuracy %", "fraud amount"] }
SELECT count(*) AS payments,
       sum(Class) AS frauds,
       round(100.0 * avg(Class), 3) AS "fraud rate %",
       round(100.0 * (1 - avg(Class)), 2) AS "naive accuracy %",
       round(sum(Amount) FILTER (Class = 1), 0) AS "fraud amount"
FROM google.ml_datasets.ulb_fraud_detection;

/* md
## 1. Fraud while customers sleep

Card traffic follows a clean daily rhythm: busy from hour 9 to 22, then collapsing below 2,000 payments an hour overnight. Across the 48 hours, legitimate traffic drops into two deep troughs between hours 2 and 6 and again between hours 26 and 29.
*/
;

-- @traffic_48h [Card payments per hour over 48 hours]
-- area { x: "hour", y: "payments", xLabel: "Elapsed hour" }
SELECT floor(Time / 3600)::int AS hour, count(*) AS payments
FROM google.ml_datasets.ulb_fraud_detection
GROUP BY ALL
ORDER BY hour;

/* md
Fraud does not keep office hours. Fold the two days onto a 24-hour clock and **the fraud rate spikes tenfold at hour 2 (1.71%, 57 frauds in 3,328 payments)** and again at hour 4 (1.04%), right when cardholders are asleep. A daytime burst also shows up at hour 11 (53 frauds).
*/
;

-- @night_rate [Fraud rate by hour of the day, % of payments]
-- radial { x: "hour", y: "fraud rate %" }
SELECT (floor(Time / 3600)::int % 24) AS hour,
       count(*) AS payments,
       sum(Class) AS frauds,
       round(100.0 * avg(Class), 3) AS "fraud rate %"
FROM google.ml_datasets.ulb_fraud_detection
GROUP BY ALL
ORDER BY hour;

/* md
## 2. One-unit tests and Benford's law

Fraudulent charges have a higher average than legitimate ones (**122.21 versus 88.29**), yet less than half the median (**9.25 versus 22.00**). The summary table and cumulative distribution explain why: the fraud curve jumps straight up at **1.00**, where thieves test stolen card numbers before trying bigger amounts.
*/
;

-- @amount_summary [Payment amounts: fraud versus legitimate charges]
SELECT if(Class = 1, 'Fraud', 'Legit') AS kind,
       count(*) AS payments,
       round(avg(Amount), 2) AS mean,
       round(median(Amount), 2) AS median,
       round(quantile_cont(Amount, 0.9), 2) AS "90th pct",
       round(max(Amount), 2) AS "max"
FROM google.ml_datasets.ulb_fraud_detection
GROUP BY ALL
ORDER BY kind;

-- @amount_ecdf [Cumulative share of payments up to 500, fraud vs 3,000 legit sample]
-- ecdf { x: "amount", color: "kind" }
SELECT 'Fraud' AS kind, Amount AS amount
FROM google.ml_datasets.ulb_fraud_detection
WHERE Class = 1 AND Amount <= 500
UNION ALL
SELECT 'Legit' AS kind, Amount AS amount
FROM (
  SELECT Amount
  FROM google.ml_datasets.ulb_fraud_detection
  WHERE Class = 0 AND Amount <= 500
) USING SAMPLE reservoir(3000 ROWS) REPEATABLE (7);

/* md
Nearly a quarter of all frauds (**113 of 492**) are for **exactly 1.00**. Another 27 are for 0.00 (zero-amount card checks) and 27 are for **99.99**, where 8.2% of all payments at that price are fraudulent.
*/
;

-- @top_fraud_amounts [Most frequent amounts among fraudulent payments]
WITH by_amt AS (
  SELECT Amount AS amount,
         count(*) FILTER (Class = 1) AS frauds,
         count(*) FILTER (Class = 0) AS legit
  FROM google.ml_datasets.ulb_fraud_detection
  GROUP BY Amount
)
SELECT amount, frauds, legit,
       round(100.0 * frauds / (frauds + legit), 2) AS "fraud rate %"
FROM by_amt
WHERE frauds > 0
ORDER BY frauds DESC, amount
LIMIT 8;

/* md
Natural prices roughly follow **Benford's law**: about 30.1% start with the digit 1, falling to 4.6% for 9. Legitimate payments track that curve loosely, with a bump at 1 partly from 1.00 charges. **Fraud breaks Benford's law sharply**: 44.5% start with 1 (from the 1.00 tests), 10.8% start with 7 (from 0.76 and 0.77), and 9.0% start with 9 (from 99.99).
*/
;

-- @benford [Leading non-zero digit of payment amounts, % vs Benford's law]
-- bar { x: "digit", y: ["fraud %", "legit %", "Benford %"], stacked: false, sort: "none" }
WITH digits AS (
  SELECT Class,
         substr(regexp_replace(printf('%.2f', Amount), '^[0.]+', ''), 1, 1)::int AS digit
  FROM google.ml_datasets.ulb_fraud_detection
  WHERE Amount >= 0.01
)
SELECT digit,
       round(100.0 * count(*) FILTER (Class = 1)
         / sum(count(*) FILTER (Class = 1)) OVER (), 2) AS "fraud %",
       round(100.0 * count(*) FILTER (Class = 0)
         / sum(count(*) FILTER (Class = 0)) OVER (), 2) AS "legit %",
       round(100.0 * log10(1.0 + 1.0 / digit), 2) AS "Benford %"
FROM digits
WHERE digit BETWEEN 1 AND 9
GROUP BY digit
ORDER BY digit;

/* md
## 3. Duplicates hidden in the ledger

Before fitting any model, check for repeated rows. **The table holds 1,081 exact duplicate rows, including 19 duplicate frauds** (leaving 473 unique fraud rows). At second 68,207 a single 1.00 fraud appears six times identically, and at second 163,152 two legitimate charges repeat 18 times each. A careless random train/test split leaks those copies across both sets and inflates accuracy.
*/
;

-- @duplicates [Most repeated identical payments, with overall duplicate totals]
WITH grouped AS (
  SELECT Time AS second, Amount AS amount, Class AS fraud, count(*) AS copies
  FROM google.ml_datasets.ulb_fraud_detection
  GROUP BY Time, Amount, V1, Class
  HAVING count(*) > 1
), totals AS (
  SELECT sum(copies - 1) AS total_dupes,
         sum(copies - 1) FILTER (fraud = 1) AS fraud_dupes
  FROM grouped
)
SELECT g.second, g.amount, if(g.fraud = 1, 'Fraud', 'Legit') AS kind,
       g.copies, t.total_dupes AS "all extra copies",
       t.fraud_dupes AS "fraud extra copies"
FROM grouped g CROSS JOIN totals t
ORDER BY g.copies DESC, g.fraud DESC, g.second
LIMIT 10;

/* md
## 4. Which anonymous components give fraud away

We do not know what `V1` to `V28` originally meant, because the data was transformed with PCA for privacy. In one pass with `COLUMNS('^V')` and `UNPIVOT`, we can measure how many standard deviations each component shifts between fraud and legitimate payments. **V17 (-7.86 sd), V14 (-7.29 sd) and V12 (-6.28 sd) separate fraud most strongly.**
*/
;

-- @separation [Top 12 components by shift of fraud mean from legit mean, in std devs]
-- bar { x: "component", y: "shift (std devs)", sort: "none", labels: "shift (std devs)", references: [{ axis: "y", value: 0 }] }
WITH shifts AS (
  SELECT (avg(COLUMNS('^V')) FILTER (Class = 1)
           - avg(COLUMNS('^V')) FILTER (Class = 0))
           / stddev_pop(COLUMNS('^V'))
  FROM google.ml_datasets.ulb_fraud_detection
)
SELECT component, round(diff, 2) AS "shift (std devs)"
FROM (UNPIVOT shifts ON COLUMNS(*) INTO NAME component VALUE diff)
ORDER BY abs(diff) DESC
LIMIT 12;

/* md
Principal components are uncorrelated across the full dataset (every pair sits at 0.00 across all 284,807 rows). **Restrict the view to the 492 fraud rows and the components snap into lockstep**: V16 and V17 correlate at +0.96, V10 and V12 at +0.83, while V4 and V11 move strongly in the opposite direction. Fraud lives along a narrow corridor inside the 28-dimensional space.
*/
;

-- @fraud_corr [Correlation among top components inside the 492 fraud rows]
-- correlation { fields: ["V3", "V4", "V7", "V10", "V11", "V12", "V14", "V16", "V17"] }
SELECT V3, V4, V7, V10, V11, V12, V14, V16, V17
FROM google.ml_datasets.ulb_fraud_detection
WHERE Class = 1;

/* md
## 5. A three-column score and its precision-recall curve

Without any training loop, average the top three negative components into a single score: `-(V17 + V14 + V12) / 3`. Bucketing by floored tenths and summing downwards with window functions produces the exact **precision and recall curve** across thresholds in one scan. **At a threshold of 3.0, this three-column rule catches 79.1% of all frauds (389 of 492) with 78.0% precision.**
*/
;

-- @pr_curve [Precision and recall of the 3-column score across thresholds]
-- line { x: "threshold", y: ["precision %", "recall %"], xLabel: "Score threshold" }
WITH by_score AS (
  SELECT floor(-(V17 + V14 + V12) / 3.0 * 10) / 10.0 AS threshold,
         count(*) AS n,
         sum(Class) AS tp_here
  FROM google.ml_datasets.ulb_fraud_detection
  GROUP BY ALL
), cum AS (
  SELECT threshold,
         sum(n) OVER (ORDER BY threshold DESC) AS flagged,
         sum(tp_here) OVER (ORDER BY threshold DESC) AS tp,
         sum(tp_here) OVER () AS total_fraud
  FROM by_score
)
SELECT threshold,
       round(100.0 * tp / flagged, 1) AS "precision %",
       round(100.0 * tp / total_fraud, 1) AS "recall %"
FROM cum
WHERE threshold BETWEEN 0.5 AND 8.0
ORDER BY threshold;

/* md
Precision and recall are statistical ratios; a card issuer pays in money. Suppose every missed fraud costs its payment `Amount`, and every false alarm costs **15** in analyst time and customer friction. Doing nothing loses all 60,128 of fraud; flagging too aggressively drowns in review fees. **Total cost bottoms out near threshold 3.0 to 3.2 at roughly 16,400**, cutting losses by more than 70%.
*/
;

-- @cost_curve [Estimated cost of missed fraud plus false alarms (15 per false alarm)]
-- line { x: "threshold", y: ["total cost", "missed fraud", "false alarm cost"], xLabel: "Score threshold" }
WITH by_score AS (
  SELECT floor(-(V17 + V14 + V12) / 3.0 * 10) / 10.0 AS threshold,
         count(*) AS n,
         sum(Class) AS tp_here,
         coalesce(sum(Amount) FILTER (Class = 1), 0.0) AS fraud_amt_here
  FROM google.ml_datasets.ulb_fraud_detection
  GROUP BY ALL
), cum AS (
  SELECT threshold,
         sum(n) OVER (ORDER BY threshold DESC) AS flagged,
         sum(tp_here) OVER (ORDER BY threshold DESC) AS tp,
         sum(fraud_amt_here) OVER (ORDER BY threshold DESC) AS caught_amt,
         sum(fraud_amt_here) OVER () AS total_fraud_amt
  FROM by_score
)
SELECT threshold,
       round(total_fraud_amt - caught_amt + 15.0 * (flagged - tp), 0) AS "total cost",
       round(total_fraud_amt - caught_amt, 0) AS "missed fraud",
       round(15.0 * (flagged - tp), 0) AS "false alarm cost"
FROM cum
WHERE threshold BETWEEN 1.0 AND 8.0
ORDER BY threshold;

/* md
## 6. Tune the alarm

Move the threshold slider to trade false alarms against missed thefts. At **3.0**, the rule flags 499 payments, catches 389 frauds and bothers only 110 legitimate customers out of 284,315.
*/
;

/* input
name: threshold
label: Score threshold
type: slider
min: 1
max: 8
step: 0.5
default: 3
*/
;

-- @alarm_metrics [Scorecard at your chosen threshold]
-- metric { y: ["flagged", "frauds caught", "precision %", "recall %", "total cost"] }
WITH scored AS (
  SELECT Class, Amount, -(V17 + V14 + V12) / 3.0 >= {{threshold}} AS flag
  FROM google.ml_datasets.ulb_fraud_detection
)
SELECT count(*) FILTER (flag) AS flagged,
       count(*) FILTER (flag AND Class = 1) AS "frauds caught",
       round(100.0 * count(*) FILTER (flag AND Class = 1)
         / nullif(count(*) FILTER (flag), 0), 1) AS "precision %",
       round(100.0 * count(*) FILTER (flag AND Class = 1)
         / sum(Class), 1) AS "recall %",
       round(coalesce(sum(Amount) FILTER (NOT flag AND Class = 1), 0)
         + 15.0 * count(*) FILTER (flag AND Class = 0), 0) AS "total cost"
FROM scored;

-- @confusion [Confusion matrix at your chosen threshold]
-- heatmap { x: "predicted", y: "actual", value: "payments" }
SELECT if(Class = 1, 'Fraud', 'Legit') AS actual,
       if(-(V17 + V14 + V12) / 3.0 >= {{threshold}}, 'Flagged', 'Cleared') AS predicted,
       count(*) AS payments
FROM google.ml_datasets.ulb_fraud_detection
GROUP BY ALL
ORDER BY actual, predicted;

/* md
**Try next:** add `-V10` or `+V11` to the score in Chapters 5 and 6 to see if four columns beat three, or change the false-alarm cost from `15.0` to `50.0` and watch the optimal threshold shift right.

Data: Machine Learning Group, Universite Libre de Bruxelles (2013 European card transactions), published as an Iceberg table by Google.
*/
;
