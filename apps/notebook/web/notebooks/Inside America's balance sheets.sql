/* md
# Inside America's balance sheets

Every quarter, public companies file their financial statements with the SEC as machine-readable XBRL facts. This table holds **215 million reported values** across twelve years of filings, including **5,210 companies** in the 2020 US-GAAP taxonomy alone, read live from Google's public Iceberg table.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change any query, or switch to **App** at the top to browse the charts and pick a company.
*/
;

-- @totals [The SEC archive and its 2020 US-GAAP snapshot in four numbers]
-- metric { y: ["all reported values", "2020 taxonomy values", "companies in 2020", "units in 2020"] }
SELECT (SELECT count(*) FROM google.sec_quarterly_financials.numbers) AS "all reported values",
       count(*) AS "2020 taxonomy values",
       count(DISTINCT company_name) AS "companies in 2020",
       count(DISTINCT units) AS "units in 2020"
FROM google.sec_quarterly_financials.numbers
WHERE version = 'us-gaap/2020';

/* md
## 1. How XBRL filled the archive

The SEC phased in tagged financial reporting starting in 2009, so the table opens small and rises to roughly **23 to 24 million values a year** from 2012 through 2017 before tapering in 2019 and stopping partway through 2020. Almost half of all rows are **point-in-time balance sheet figures** (`number_of_quarters = 0`), while the rest measure one-quarter, year-to-date, or full-year flows.
*/
;

-- @by_year [Reported values by period-end year (2009-2020) and reporting window]
-- area { x: "year", y: "values", color: "window" }
SELECT make_date((period_end_date // 10000)::int, 1, 1) AS year,
       CASE number_of_quarters
         WHEN 0 THEN 'Point in time (0Q)'
         WHEN 1 THEN 'Single quarter (1Q)'
         WHEN 4 THEN 'Full year (4Q)'
         ELSE 'Multi-quarter (2Q, 3Q, other)'
       END AS window,
       count(*) AS values
FROM google.sec_quarterly_financials.numbers
WHERE period_end_date BETWEEN 20090101 AND 20201231
GROUP BY ALL
ORDER BY ALL;

/* md
The archive also has a notable gap near the end. **Annual December-31 rows fall sharply in 2019**, from 2.03 million in 2018 to 473 thousand, because much of the early-2020 annual filing wave is missing from this snapshot.
*/
;

-- @dec31_gap [December 31 full-year rows by year, showing the 2019 drop]
-- bar { x: "year", y: "rows", sort: "none" }
SELECT (period_end_date // 10000)::varchar AS year, count(*) AS rows
FROM google.sec_quarterly_financials.numbers
WHERE number_of_quarters = 4
  AND period_end_date % 10000 = 1231
  AND period_end_date BETWEEN 20100101 AND 20201231
GROUP BY ALL
ORDER BY year;

/* md
## 2. The tags everybody agrees on, and the one they don't

Out of thousands of standard XBRL tags (plus a vast long tail of custom tags invented by single companies), only a handful are nearly universal in `us-gaap/2020`: `Assets` (5,167 companies), `LiabilitiesAndStockholdersEquity` (5,163), and `NetIncomeLoss` (4,900). **Revenue is missing from the top twelve** because companies split across `Revenues`, `RevenueFromContractWithCustomerExcludingAssessedTax`, and industry-specific sales tags.
*/
;

-- @top_tags [Most common whole-company tags in us-gaap/2020, by company count]
-- bar { x: "tag", y: "companies", sort: "none" }
SELECT CASE measure_tag
         WHEN 'Assets' THEN 'Assets'
         WHEN 'LiabilitiesAndStockholdersEquity' THEN 'Liab. & Equity'
         WHEN 'NetCashProvidedByUsedInOperatingActivities' THEN 'Operating Cash Flow'
         WHEN 'NetCashProvidedByUsedInFinancingActivities' THEN 'Financing Cash Flow'
         WHEN 'NetIncomeLoss' THEN 'Net Income'
         WHEN 'StockholdersEquity' THEN 'Stockholders Equity'
         WHEN 'RetainedEarningsAccumulatedDeficit' THEN 'Retained Earnings'
         WHEN 'NetCashProvidedByUsedInInvestingActivities' THEN 'Investing Cash Flow'
         WHEN 'CashAndCashEquivalentsAtCarryingValue' THEN 'Cash & Equivalents'
         WHEN 'Liabilities' THEN 'Liabilities'
         WHEN 'CommonStockValue' THEN 'Common Stock'
         WHEN 'IncomeTaxExpenseBenefit' THEN 'Income Tax'
       END AS tag,
       count(DISTINCT company_name) AS companies
FROM google.sec_quarterly_financials.numbers
WHERE version = 'us-gaap/2020' AND num_dimensions = 0
  AND measure_tag IN (
    'Assets', 'LiabilitiesAndStockholdersEquity',
    'NetCashProvidedByUsedInOperatingActivities',
    'NetCashProvidedByUsedInFinancingActivities',
    'NetIncomeLoss', 'StockholdersEquity',
    'RetainedEarningsAccumulatedDeficit',
    'NetCashProvidedByUsedInInvestingActivities',
    'CashAndCashEquivalentsAtCarryingValue', 'Liabilities',
    'CommonStockValue', 'IncomeTaxExpenseBenefit'
  )
GROUP BY ALL
ORDER BY companies DESC;

/* md
## 3. The calendar of corporate America

Public companies can end their fiscal year in any month, and retailers often pick January so holiday returns settle first. Still, **December dominates the corporate calendar**: among full-year `us-gaap/2020` filers, December accounts for more companies than the other eleven months combined, with smaller peaks in June, September, and March.
*/
;

-- @fiscal_calendar [Companies with full-year filings in us-gaap/2020, by period-end month]
-- radial { x: "month", y: "companies" }
SELECT lpad((period_end_date // 100 % 100)::varchar, 2, '0') || ' '
         || strftime(make_date(2020, (period_end_date // 100 % 100)::int, 1), '%b') AS month,
       count(DISTINCT company_name) AS companies
FROM google.sec_quarterly_financials.numbers
WHERE version = 'us-gaap/2020' AND num_dimensions = 0
  AND number_of_quarters = 4 AND period_end_date BETWEEN 20190101 AND 20201231
GROUP BY ALL
ORDER BY month;

/* md
Not every figure in an SEC filing is in US dollars. Foreign issuers and multinational footnotes also report in **Chinese yuan, Canadian dollars, Swiss francs, Japanese yen, euros, Korean won, and Indian rupees**, alongside non-currency units such as shares, pure ratios, square feet, and barrels of oil.
*/
;

-- @currencies [Non-USD currencies in us-gaap/2020 filings, by reported values]
-- donut { x: "currency", y: "values", maxSeries: 7, showOther: true }
SELECT units AS currency, count(*) AS values
FROM google.sec_quarterly_financials.numbers
WHERE version = 'us-gaap/2020'
  AND regexp_full_match(units, '^[A-Z]{3}$')
  AND units <> 'USD'
GROUP BY ALL
ORDER BY values DESC;

/* md
## 4. One quarter that split the economy

Companies re-report earlier quarters inside later filings, so we collapse duplicates to one value per company and quarter using `median(value)`. Across 2019 and 2020 in `us-gaap/2020`, **the second quarter of 2020 splits six household names into two worlds**: Amazon's net income rose to $5.24 billion and $6.33 billion in Q2 and Q3 2020, while Delta reported losses of $5.72 billion and $5.38 billion and Disney posted a $4.72 billion loss in Q2. Quarters missing from this taxonomy are simply bridged by the line.
*/
;

-- @famous_quarters [Quarterly net income of six major companies, 2019-2020, billions USD]
-- line { x: "quarter", y: "net income", color: "company", yFormat: "$,.1f" }
SELECT strptime(period_end_date::varchar, '%Y%m%d')::date AS quarter,
       CASE company_name
         WHEN 'APPLE INC' THEN 'Apple'
         WHEN 'MICROSOFT CORP' THEN 'Microsoft'
         WHEN 'AMAZON COM INC' THEN 'Amazon'
         WHEN 'ALPHABET INC.' THEN 'Alphabet'
         WHEN 'WALT DISNEY CO' THEN 'Disney'
         WHEN 'DELTA AIR LINES, INC.' THEN 'Delta'
       END AS company,
       round(median(value) / 1e9, 2) AS "net income"
FROM google.sec_quarterly_financials.numbers
WHERE version = 'us-gaap/2020' AND units = 'USD'
  AND num_dimensions = 0 AND number_of_quarters = 1
  AND period_end_date BETWEEN 20190101 AND 20201031
  AND measure_tag = 'NetIncomeLoss'
  AND company_name IN (
    'APPLE INC', 'MICROSOFT CORP', 'AMAZON COM INC',
    'ALPHABET INC.', 'WALT DISNEY CO', 'DELTA AIR LINES, INC.'
  )
GROUP BY ALL
ORDER BY company, quarter;

/* md
## 5. From $274.5 billion to $57.4 billion

For a single fiscal year, the tags of an income statement reconstruct the entire path from top line to bottom line. In fiscal 2020 (ended September 30, 2020), **Apple turned $274.51 billion of revenue into $57.41 billion of net income**, after $169.56 billion in cost of sales, $18.75 billion in research and development, $19.92 billion in selling and administrative costs, $0.80 billion in other income, and $9.68 billion in taxes.
*/
;

-- @apple_waterfall [Apple FY2020 income statement waterfall, billions USD]
-- waterfall { x: "line item", y: "billions", yFormat: "$,.1f" }
WITH items AS (
  SELECT measure_tag, median(value) / 1e9 AS val
  FROM google.sec_quarterly_financials.numbers
  WHERE version = 'us-gaap/2020' AND company_name = 'APPLE INC'
    AND units = 'USD' AND num_dimensions = 0 AND number_of_quarters = 4
    AND period_end_date = 20200930
    AND measure_tag IN (
      'RevenueFromContractWithCustomerExcludingAssessedTax',
      'CostOfGoodsAndServicesSold', 'ResearchAndDevelopmentExpense',
      'SellingGeneralAndAdministrativeExpense',
      'NonoperatingIncomeExpense', 'IncomeTaxExpenseBenefit'
    )
  GROUP BY ALL
), steps(ord, item, tag, sign) AS (
  VALUES (1, 'Revenue', 'RevenueFromContractWithCustomerExcludingAssessedTax', 1),
         (2, 'Cost of sales', 'CostOfGoodsAndServicesSold', -1),
         (3, 'R&D', 'ResearchAndDevelopmentExpense', -1),
         (4, 'SG&A', 'SellingGeneralAndAdministrativeExpense', -1),
         (5, 'Other income', 'NonoperatingIncomeExpense', 1),
         (6, 'Income tax', 'IncomeTaxExpenseBenefit', -1)
)
SELECT s.item AS "line item", round(s.sign * i.val, 2) AS billions
FROM steps s JOIN items i ON s.tag = i.measure_tag
ORDER BY s.ord;

/* md
## 6. Research budgets and stock pay

Compare nine-month 2020 filings (`number_of_quarters = 3`) across companies with at least $1 billion in revenue that report both R&D and stock-based compensation. **Software and chip companies spend heavily on both, while drugmakers spend heavily on R&D with much smaller stock compensation**: Salesforce, VMware, Nvidia, Broadcom, Facebook, and Alphabet put 7% to 11% of revenue into stock pay, whereas Merck, Bristol Myers Squibb, and Eli Lilly spend over 20% on R&D and under 2% on stock pay.
*/
;

-- @rd_vs_sbc [R&D vs stock-based compensation as % of revenue, nine months of 2020]
-- scatter { x: "R&D % of revenue", y: "stock comp % of revenue", color: "revenue tier" }
WITH dedup AS (
  SELECT company_name, measure_tag, arg_max(value, period_end_date) AS val
  FROM google.sec_quarterly_financials.numbers
  WHERE version = 'us-gaap/2020' AND units = 'USD'
    AND num_dimensions = 0 AND number_of_quarters = 3
    AND period_end_date BETWEEN 20200601 AND 20201031
    AND measure_tag IN (
      'Revenues', 'RevenueFromContractWithCustomerExcludingAssessedTax',
      'ResearchAndDevelopmentExpense', 'ShareBasedCompensation'
    )
  GROUP BY ALL
), pivoted AS (
  SELECT company_name,
         max(val) FILTER (measure_tag IN (
           'Revenues',
           'RevenueFromContractWithCustomerExcludingAssessedTax')) / 1e9 AS rev_b,
         max(val) FILTER (measure_tag = 'ResearchAndDevelopmentExpense') / 1e9 AS rd_b,
         max(val) FILTER (measure_tag = 'ShareBasedCompensation') / 1e9 AS sbc_b
  FROM dedup
  GROUP BY ALL
)
SELECT company_name,
       CASE WHEN rev_b >= 20 THEN '$20B+' WHEN rev_b >= 5 THEN '$5B to $20B'
            ELSE '$1B to $5B' END AS "revenue tier",
       round(100.0 * rd_b / rev_b, 1) AS "R&D % of revenue",
       round(100.0 * sbc_b / rev_b, 1) AS "stock comp % of revenue"
FROM pivoted
WHERE rev_b >= 1 AND rd_b > 0 AND sbc_b > 0
  AND rd_b / rev_b <= 0.6 AND sbc_b / rev_b <= 0.4
ORDER BY rev_b DESC;

/* md
## 7. First digits and Benford's law

Take the leading non-zero digit of all 3.04 million non-zero whole-company USD values in `us-gaap/2020`. **Digit 1 appears 30.98% of the time and digit 9 just 4.46%**, tracking Benford's curve `log10(1 + 1/d)` within a percentage point on every digit. That fit is not magic and departures alone never prove wrongdoing: any pool of numbers spanning several orders of magnitude, from small tax lines to hundred-billion-dollar balance sheets, spends more logarithmic width between 1 and 2 than between 8 and 9.
*/
;

-- @benford [First significant digit of 3.04M USD values in us-gaap/2020 vs Benford's law, %]
-- bar { x: "digit", y: ["reported %", "Benford %"], stacked: false, sort: "none" }
SELECT floor(abs(value) / pow(10, floor(log10(abs(value)))))::int::varchar AS digit,
       round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS "reported %",
       round(100.0 * log10(1.0 + 1.0
         / floor(abs(value) / pow(10, floor(log10(abs(value)))))::int), 2) AS "Benford %"
FROM google.sec_quarterly_financials.numbers
WHERE version = 'us-gaap/2020' AND units = 'USD'
  AND num_dimensions = 0 AND value <> 0 AND isfinite(value)
GROUP BY ALL
ORDER BY digit;

/* md
## 8. Off by a factor of a thousand

Because companies type tables in thousands or millions and tag them with a scale multiplier, one mismatched scale attribute multiplies a reported figure by 1,000. Comparing December 31, 2019 balance-sheet values that appear more than once in `us-gaap/2020` surfaces **exact 1,000x differences**, from lease liabilities reported at $120.15 million and $120.15 billion to bank assets reported at $5.02 million and $5.02 billion.
*/
;

-- @scale_errors [Dec 31, 2019 balance-sheet items reported 1,000x apart in us-gaap/2020, $M]
WITH base AS (
  SELECT company_name, measure_tag,
         min(abs(value)) AS min_v, max(abs(value)) AS max_v
  FROM google.sec_quarterly_financials.numbers
  WHERE version = 'us-gaap/2020' AND units = 'USD'
    AND num_dimensions = 0 AND number_of_quarters = 0
    AND period_end_date = 20191231
    AND abs(value) >= 1000000
  GROUP BY ALL
  HAVING max(abs(value)) / min(abs(value)) BETWEEN 900 AND 1100
)
SELECT company_name AS company, measure_tag AS tag,
       DATE '2019-12-31' AS period,
       round(min_v / 1e6, 2) AS "lower ($M)",
       round(max_v / 1e6, 2) AS "higher ($M)",
       round(max_v / min_v, 1) AS ratio
FROM base
QUALIFY row_number() OVER (PARTITION BY company_name ORDER BY max_v DESC, measure_tag) = 1
ORDER BY max_v DESC
LIMIT 12;

/* md
## 9. Pick a company

Choose any company below to inspect its quarterly revenue and net income in `us-gaap/2020`, followed by its latest reported balance sheet and cash flow figures.
*/
;

/* input
name: company
label: Company
type: dropdown
options: [APPLE INC, MICROSOFT CORP, AMAZON COM INC, ALPHABET INC., FACEBOOK INC, NETFLIX INC, NVIDIA CORP, WALT DISNEY CO]
default: APPLE INC
*/
;

-- @company_quarters [Quarterly revenue and net income for the selected company, billions USD]
-- bar { x: "quarter", y: ["revenue", "net income"], stacked: false, sort: "none", yFormat: "$,.1f" }
SELECT strptime(period_end_date::varchar, '%Y%m%d')::date::varchar AS quarter,
       round(max(val) FILTER (measure_tag <> 'NetIncomeLoss') / 1e9, 2) AS revenue,
       round(max(val) FILTER (measure_tag = 'NetIncomeLoss') / 1e9, 2) AS "net income"
FROM (
  SELECT period_end_date, measure_tag, median(value) AS val
  FROM google.sec_quarterly_financials.numbers
  WHERE version = 'us-gaap/2020' AND company_name = {{company}}
    AND units = 'USD' AND num_dimensions = 0 AND number_of_quarters = 1
    AND period_end_date BETWEEN 20190101 AND 20201031
    AND measure_tag IN (
      'Revenues', 'SalesRevenueNet',
      'RevenueFromContractWithCustomerExcludingAssessedTax',
      'NetIncomeLoss'
    )
  GROUP BY ALL
)
GROUP BY ALL
ORDER BY quarter;

-- @company_snapshot [Latest reported balance sheet and cash flow items, billions USD]
SELECT CASE measure_tag
         WHEN 'Assets' THEN 'Total assets'
         WHEN 'Liabilities' THEN 'Total liabilities'
         WHEN 'StockholdersEquity' THEN 'Stockholders equity'
         WHEN 'CashAndCashEquivalentsAtCarryingValue' THEN 'Cash and equivalents'
         WHEN 'NetCashProvidedByUsedInOperatingActivities' THEN 'Operating cash flow'
         WHEN 'ResearchAndDevelopmentExpense' THEN 'Research and development'
         WHEN 'ShareBasedCompensation' THEN 'Stock-based compensation'
       END AS item,
       strptime(max(period_end_date)::varchar, '%Y%m%d')::date AS "period end",
       arg_max(number_of_quarters, period_end_date) AS quarters,
       round(arg_max(value, period_end_date) / 1e9, 2) AS "billions USD"
FROM google.sec_quarterly_financials.numbers
WHERE version = 'us-gaap/2020' AND company_name = {{company}}
  AND units = 'USD' AND num_dimensions = 0
  AND period_end_date >= 20190101
  AND measure_tag IN (
    'Assets', 'Liabilities', 'StockholdersEquity',
    'CashAndCashEquivalentsAtCarryingValue',
    'NetCashProvidedByUsedInOperatingActivities',
    'ResearchAndDevelopmentExpense', 'ShareBasedCompensation'
  )
GROUP BY ALL
ORDER BY "billions USD" DESC;

/* md
**Try next:** switch the dropdown to `WALT DISNEY CO` or `AMAZON COM INC` to compare their 2020 quarters, or swap `us-gaap/2020` for `ifrs/2019` in the currency donut to see foreign 20-F filers.

Data: [SEC Financial Statement Data Sets](https://www.sec.gov/dera/data/financial-statement-data-sets), published as an Iceberg table by Google.
*/
;
