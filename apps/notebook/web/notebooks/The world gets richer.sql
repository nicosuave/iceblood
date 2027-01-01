/* md
# The world gets richer

In 1960, world GDP per person was **$3,585** in constant 2015 dollars. By 2019 it reached **$11,012**, more than tripling while world population more than doubled from 3.0 billion to 7.7 billion. This notebook reads **7.87 million** rows of World Development Indicators from 1960 to 2020 across 217 countries and 48 aggregate groups.

Run a cell with *Ctrl* or *Cmd* and *Enter*, edit any query, or switch to **App** at the top to focus on the charts.
*/
;

-- @headline [The world in 2019, in constant 2015 US$ and population shares]
-- metric { y: ["GDP per capita, 2015 $", "times 1960 income", "urban population, %", "internet users, %"] }
SELECT round(first(value) FILTER (indicator_code = 'NY.GDP.PCAP.KD' AND year = 2019))
         AS "GDP per capita, 2015 $",
       round(first(value) FILTER (indicator_code = 'NY.GDP.PCAP.KD' AND year = 2019)
         / first(value) FILTER (indicator_code = 'NY.GDP.PCAP.KD' AND year = 1960), 2)
         AS "times 1960 income",
       round(first(value) FILTER (indicator_code = 'SP.URB.TOTL.IN.ZS' AND year = 2019), 1)
         AS "urban population, %",
       round(first(value) FILTER (indicator_code = 'IT.NET.USER.ZS' AND year = 2019), 1)
         AS "internet users, %"
FROM google.world_bank_wdi.indicators_data
WHERE country_code = 'WLD' AND year IN (1960, 2019)
  AND indicator_code IN ('NY.GDP.PCAP.KD', 'SP.URB.TOTL.IN.ZS', 'IT.NET.USER.ZS');

/* md
## 1. China, India, and the rest

To compare incomes across decades without inflation distorting the curve, use constant 2015 US dollars (`NY.GDP.PCAP.KD`). On a log scale, steep lines mean fast compound growth. **China started poorer than India in 1960 ($238 vs $303) and multiplied its income per person 44-fold to $10,370 by 2020**, making it the only economy in this group that grew through 2020.

South Korea climbed 31-fold from $1,027 to $31,361, while India multiplied sixfold to $1,812. Brazil rose rapidly until 1980 and then flattened out, and Nigeria ended 2020 below double its 1960 level.
*/
;

-- @trajectories [GDP per capita in constant 2015 US$, log scale, 1960 to 2020]
-- line { x: "year", y: "GDP per capita", color: "country", yScale: "log", yFormat: "$,.0f" }
SELECT make_date(d.year, 1, 1) AS year,
       c.short_name AS country, round(d.value, 0) AS "GDP per capita"
FROM google.world_bank_wdi.indicators_data d
JOIN google.world_bank_wdi.country_summary c USING (country_code)
WHERE d.indicator_code = 'NY.GDP.PCAP.KD'
  AND d.country_code IN ('USA', 'KOR', 'WLD', 'CHN', 'BRA', 'NGA', 'IND')
ORDER BY d.year, country;

/* md
## 2. Electricity, phones, and the internet

Modern infrastructure spread on steep S-curves. **In 2007 the world crossed two thresholds at once: half of humanity lived in cities (50.1%) and mobile subscriptions passed 50 per 100 people (50.3).** Mobile subscriptions needed just seven years to jump from 12 per 100 in 2000 to 50 in 2007, and passed 100 per 100 in 2016. Internet adoption reached 10.5% in 2002 and crossed 50% in 2019 (56.7%), while electricity access reached 90.1% in 2019.
*/
;

-- @adoption [Global adoption curves, 1990 to 2020 (% of people, or per 100 for mobile)]
-- line { x: "year", y: ["electricity %", "urban %", "internet %", "mobile per 100"], yLabel: "Percent / per 100" }
SELECT make_date(year, 1, 1) AS year,
       round(first(value) FILTER (indicator_code = 'EG.ELC.ACCS.ZS'), 1) AS "electricity %",
       round(first(value) FILTER (indicator_code = 'SP.URB.TOTL.IN.ZS'), 1) AS "urban %",
       round(first(value) FILTER (indicator_code = 'IT.NET.USER.ZS'), 1) AS "internet %",
       round(first(value) FILTER (indicator_code = 'IT.CEL.SETS.P2'), 1) AS "mobile per 100"
FROM google.world_bank_wdi.indicators_data
WHERE country_code = 'WLD' AND year >= 1990
  AND indicator_code IN (
    'EG.ELC.ACCS.ZS', 'SP.URB.TOTL.IN.ZS', 'IT.NET.USER.ZS', 'IT.CEL.SETS.P2'
  )
GROUP BY ALL
ORDER BY year;

/* md
Individual countries went online at wildly different speeds. Requiring an earlier reading below 10% removes places like Kosovo and Nauru whose first recorded reading was already above 50%. **South Korea jumped from 10% to 50% internet use in two years (1999 to 2001)**, and Canada and the Slovak Republic made the leap in three, while Egypt and St. Lucia took 15 years.
*/
;

-- @net_speed [Fastest and slowest climbs from 10% to 50% internet use, in years]
-- bar { x: "country", y: "years", sort: "none", labels: "years", yLabel: "Years from 10% to 50%" }
WITH milestones AS (
  SELECT c.short_name AS country,
         min(d.year) FILTER (d.value < 10) AS under_10,
         min(d.year) FILTER (d.value >= 10) AS yr_10,
         min(d.year) FILTER (d.value >= 50) AS yr_50
  FROM google.world_bank_wdi.indicators_data d
  JOIN google.world_bank_wdi.country_summary c USING (country_code)
  WHERE d.indicator_code = 'IT.NET.USER.ZS' AND c.region IS NOT NULL
  GROUP BY ALL
  HAVING under_10 < yr_10 AND yr_50 > yr_10
)
SELECT country, yr_50 - yr_10 AS years, yr_10 AS "hit 10%", yr_50 AS "hit 50%"
FROM milestones
QUALIFY row_number() OVER (ORDER BY years ASC, yr_50 ASC) <= 6
     OR row_number() OVER (ORDER BY years DESC, yr_50 DESC) <= 6
ORDER BY years ASC, yr_50 ASC;

/* md
## 3. Leaving the farm, trading across borders

As countries get richer, people move to cities and farming shrinks as a share of the economy. In 2019, **agriculture still made up 26.2% of GDP in low-income countries versus 1.2% in high-income ones**. China stood at 60.3% urban and 7.1% agriculture, while India remained mostly rural at 34.5% urban and 16.7% agriculture.
*/
;

-- @urban_ag [Urban share of population vs agriculture share of GDP, 2019 (%)]
-- scatter { x: "urban %", y: "agriculture % of GDP", color: "region", xLabel: "Urban population (%)", yLabel: "Agriculture (% of GDP)" }
SELECT c.short_name AS country, c.region,
       round(first(d.value) FILTER (d.indicator_code = 'SP.URB.TOTL.IN.ZS'), 1) AS "urban %",
       round(first(d.value) FILTER (d.indicator_code = 'NV.AGR.TOTL.ZS'), 1)
         AS "agriculture % of GDP"
FROM google.world_bank_wdi.indicators_data d
JOIN google.world_bank_wdi.country_summary c USING (country_code)
WHERE d.indicator_code IN ('SP.URB.TOTL.IN.ZS', 'NV.AGR.TOTL.ZS')
  AND d.year = 2019 AND c.region IS NOT NULL
GROUP BY ALL
HAVING "urban %" IS NOT NULL AND "agriculture % of GDP" IS NOT NULL
ORDER BY "urban %";

/* md
World trade (exports plus imports divided by GDP) tells the story of globalization in one curve. **Trade more than doubled from 25.0% of world GDP in 1970 to a peak of 61.0% in 2008**, then flattened in the 2010s and fell to 51.6% in 2020. Small trading hubs sit far above 100%, led in 2019 by Luxembourg (380%), Hong Kong SAR, China (354%), and Singapore (324%).
*/
;

-- @world_trade [World trade (exports plus imports) as % of GDP, 1970 to 2020]
-- area { x: "year", y: "trade % of GDP", yLabel: "% of GDP" }
SELECT make_date(year, 1, 1) AS year, round(value, 1) AS "trade % of GDP"
FROM google.world_bank_wdi.indicators_data
WHERE indicator_code = 'NE.TRD.GNFS.ZS' AND country_code = 'WLD'
ORDER BY year;

/* md
## 4. The carbon bill of getting rich

Comparing living standards across countries in a single year works best in purchasing-power-parity dollars (`NY.GDP.PCAP.PP.KD`, constant 2017 international dollars). Because CO2 data ends in 2018 (both 2019 and 2020 have zero rows), this scatter uses 2018. **Richer countries emit more CO2 per person, but income does not dictate the bill**: at roughly $45,000 to $71,000 PPP, Canada (15.5 tons), Australia (15.5), and the United States (15.2) emit three to four times as much per person as France (4.6), Switzerland (4.4), and Sweden (3.5).
*/
;

-- @co2_income [CO2 per person vs GDP per capita (PPP, constant 2017 $), 2018]
-- scatter { x: "GDP per capita, PPP", y: "CO2 tons per capita", color: "region", xFormat: "$,.0f", yLabel: "Metric tons per person" }
SELECT c.short_name AS country, c.region,
       round(first(d.value) FILTER (d.indicator_code = 'NY.GDP.PCAP.PP.KD'), 0)
         AS "GDP per capita, PPP",
       round(first(d.value) FILTER (d.indicator_code = 'EN.ATM.CO2E.PC'), 2)
         AS "CO2 tons per capita"
FROM google.world_bank_wdi.indicators_data d
JOIN google.world_bank_wdi.country_summary c USING (country_code)
WHERE d.indicator_code IN ('NY.GDP.PCAP.PP.KD', 'EN.ATM.CO2E.PC')
  AND d.year = 2018 AND c.region IS NOT NULL
GROUP BY ALL
HAVING "GDP per capita, PPP" IS NOT NULL AND "CO2 tons per capita" IS NOT NULL
ORDER BY "CO2 tons per capita" DESC;

/* md
## 5. Inequality: who shares the gains

The Gini index runs from 0 (equal) to 100 (all income to one person). Household surveys are infrequent, so this chart takes each country's latest reading since 2010. **Sub-Saharan Africa holds the six highest Gini scores in the dataset**, led by South Africa (63.0) and Namibia (59.1), while Central and Eastern Europe occupy five of the six lowest spots around 25 alongside the United Arab Emirates (26.0).
*/
;

-- @gini_extremes [Six most and six least unequal countries, latest Gini index since 2010]
-- bar { x: "country", y: "Gini", sort: "none", labels: "Gini", yLabel: "Gini index (0-100)" }
WITH latest AS (
  SELECT c.short_name AS country,
         max(d.year) AS year,
         round(arg_max(d.value, d.year), 1) AS "Gini"
  FROM google.world_bank_wdi.indicators_data d
  JOIN google.world_bank_wdi.country_summary c USING (country_code)
  WHERE d.indicator_code = 'SI.POV.GINI' AND d.year >= 2010 AND c.region IS NOT NULL
  GROUP BY ALL
)
SELECT country, "Gini", year
FROM latest
QUALIFY row_number() OVER (ORDER BY "Gini" DESC) <= 6
     OR row_number() OVER (ORDER BY "Gini" ASC) <= 6
ORDER BY "Gini" DESC;

/* md
## 6. How indicators move together, and where the gaps are

Across all countries in 2018, development moves as a bundle. **Life expectancy correlates at +0.84 with internet use, +0.70 with GDP per capita, and -0.70 with agriculture's share of GDP**, while GDP per capita correlates at +0.74 with CO2 per person. Trade stands mostly apart (+0.31 with life expectancy) because both wealthy hubs and small developing economies trade heavily.
*/
;

-- @corr_matrix [Correlation across seven development indicators, 2018]
-- correlation { fields: ["GDP PPP", "life expectancy", "CO2", "internet %", "urban %", "agriculture %", "trade %"] }
SELECT first(d.value) FILTER (d.indicator_code = 'NY.GDP.PCAP.PP.KD') AS "GDP PPP",
       first(d.value) FILTER (d.indicator_code = 'SP.DYN.LE00.IN') AS "life expectancy",
       first(d.value) FILTER (d.indicator_code = 'EN.ATM.CO2E.PC') AS "CO2",
       first(d.value) FILTER (d.indicator_code = 'IT.NET.USER.ZS') AS "internet %",
       first(d.value) FILTER (d.indicator_code = 'SP.URB.TOTL.IN.ZS') AS "urban %",
       first(d.value) FILTER (d.indicator_code = 'NV.AGR.TOTL.ZS') AS "agriculture %",
       first(d.value) FILTER (d.indicator_code = 'NE.TRD.GNFS.ZS') AS "trade %"
FROM google.world_bank_wdi.indicators_data d
JOIN google.world_bank_wdi.country_summary c USING (country_code)
WHERE d.year = 2018 AND c.region IS NOT NULL
  AND d.indicator_code IN (
    'NY.GDP.PCAP.PP.KD', 'SP.DYN.LE00.IN', 'EN.ATM.CO2E.PC',
    'IT.NET.USER.ZS', 'SP.URB.TOTL.IN.ZS', 'NV.AGR.TOTL.ZS', 'NE.TRD.GNFS.ZS'
  )
GROUP BY d.country_code;

/* md
Before trusting any multi-decade chart, check which years are missing. Overall rows in `indicators_data` drop from 204,790 in 2018 to 182,393 in 2019 and **114,394 in 2020, when life expectancy, CO2, electricity, and Gini all fall to zero**. Earlier decades have holes too: PPP GDP and electricity start only in 1990, and even in the 2010s Gini averages only 33.4% country coverage.
*/
;

-- @coverage_heatmap [Share of 217 countries with data, by indicator and period (%)]
-- heatmap { x: "period", y: "indicator", value: "coverage %" }
WITH binned AS (
  SELECT d.indicator_code,
         CASE WHEN d.year = 2020 THEN '2020'
              ELSE (d.year // 10 * 10)::varchar || 's' END AS period,
         d.country_code, d.year
  FROM google.world_bank_wdi.indicators_data d
  JOIN google.world_bank_wdi.country_summary c USING (country_code)
  WHERE c.region IS NOT NULL
    AND d.indicator_code IN (
      'SP.POP.TOTL', 'SP.URB.TOTL.IN.ZS', 'SP.DYN.LE00.IN', 'NY.GDP.PCAP.KD',
      'NY.GDP.PCAP.PP.KD', 'EN.ATM.CO2E.PC', 'EG.ELC.ACCS.ZS',
      'IT.NET.USER.ZS', 'IT.CEL.SETS.P2', 'NV.AGR.TOTL.ZS',
      'NE.TRD.GNFS.ZS', 'SI.POV.GINI'
    )
), per_year AS (
  SELECT indicator_code, period, year, count(DISTINCT country_code) AS n
  FROM binned
  GROUP BY ALL
), grid AS (
  SELECT s.series_code AS indicator_code,
         CASE s.series_code
           WHEN 'SP.POP.TOTL' THEN 'Population'
           WHEN 'SP.URB.TOTL.IN.ZS' THEN 'Urban %'
           WHEN 'SP.DYN.LE00.IN' THEN 'Life expectancy'
           WHEN 'NY.GDP.PCAP.KD' THEN 'GDP/cap (2015 $)'
           WHEN 'NY.GDP.PCAP.PP.KD' THEN 'GDP/cap (PPP)'
           WHEN 'EN.ATM.CO2E.PC' THEN 'CO2/cap'
           WHEN 'EG.ELC.ACCS.ZS' THEN 'Electricity %'
           WHEN 'IT.NET.USER.ZS' THEN 'Internet %'
           WHEN 'IT.CEL.SETS.P2' THEN 'Mobile/100'
           WHEN 'NV.AGR.TOTL.ZS' THEN 'Agriculture %'
           WHEN 'NE.TRD.GNFS.ZS' THEN 'Trade %'
           WHEN 'SI.POV.GINI' THEN 'Gini index'
         END AS indicator,
         p.period, p.n_years
  FROM google.world_bank_wdi.series_summary s
  CROSS JOIN (
    VALUES ('1960s', 10), ('1970s', 10), ('1980s', 10), ('1990s', 10),
           ('2000s', 10), ('2010s', 10), ('2020', 1)
  ) AS p(period, n_years)
  WHERE s.series_code IN (
    'SP.POP.TOTL', 'SP.URB.TOTL.IN.ZS', 'SP.DYN.LE00.IN', 'NY.GDP.PCAP.KD',
    'NY.GDP.PCAP.PP.KD', 'EN.ATM.CO2E.PC', 'EG.ELC.ACCS.ZS',
    'IT.NET.USER.ZS', 'IT.CEL.SETS.P2', 'NV.AGR.TOTL.ZS',
    'NE.TRD.GNFS.ZS', 'SI.POV.GINI'
  )
)
SELECT g.indicator, g.period,
       round(100.0 * coalesce(sum(y.n), 0) / (217.0 * g.n_years), 1) AS "coverage %"
FROM grid g
LEFT JOIN per_year y USING (indicator_code, period)
GROUP BY g.indicator, g.period, g.n_years
ORDER BY g.indicator, g.period;

-- @indicator_defs [Definitions and year spans of the indicators used (from series_summary)]
WITH spans AS (
  SELECT indicator_code, min(year) AS first_year, max(year) AS last_year,
         count(*) AS rows
  FROM google.world_bank_wdi.indicators_data
  WHERE indicator_code IN (
    'NY.GDP.PCAP.KD', 'NY.GDP.PCAP.PP.KD', 'SP.DYN.LE00.IN', 'EN.ATM.CO2E.PC',
    'EG.ELC.ACCS.ZS', 'IT.NET.USER.ZS', 'IT.CEL.SETS.P2',
    'NV.AGR.TOTL.ZS', 'SP.URB.TOTL.IN.ZS', 'NE.TRD.GNFS.ZS', 'SI.POV.GINI'
  )
  GROUP BY ALL
)
SELECT s.series_code AS code, s.indicator_name AS indicator,
       sp.first_year::varchar AS "from", sp.last_year::varchar AS "to", sp.rows,
       left(s.long_definition, 120) AS definition
FROM google.world_bank_wdi.series_summary s
JOIN spans sp ON s.series_code = sp.indicator_code
ORDER BY s.series_code;

/* md
## 7. Gapminder in one slider

Drag the year slider from 1960 to 2019 to watch the world climb up and to the right. Constant 2015 US dollars keep the scale fixed across all six decades, and the log axis lets a move from $500 to $5,000 show as clearly as $5,000 to $50,000. Remember that earlier years have fewer GDP readings (87 countries in 1960 vs 202 in 2019).
*/
;

/* input
name: year
label: Year
type: slider
min: 1960
max: 2019
step: 1
default: 2018
*/
;

-- @gapminder [Income (constant 2015 US$, log) against life expectancy in the chosen year]
-- scatter { x: "life expectancy", y: "GDP per capita", color: "region", yScale: "log", yFormat: "$,.0f", xLabel: "Life expectancy at birth (years)" }
SELECT c.short_name AS country, c.region,
       round(first(d.value) FILTER (d.indicator_code = 'SP.DYN.LE00.IN'), 1)
         AS "life expectancy",
       round(first(d.value) FILTER (d.indicator_code = 'NY.GDP.PCAP.KD'), 0)
         AS "GDP per capita"
FROM google.world_bank_wdi.indicators_data d
JOIN google.world_bank_wdi.country_summary c USING (country_code)
WHERE d.year = {{year}} AND c.region IS NOT NULL
  AND d.indicator_code IN ('SP.DYN.LE00.IN', 'NY.GDP.PCAP.KD')
GROUP BY ALL
HAVING "life expectancy" IS NOT NULL AND "GDP per capita" IS NOT NULL
ORDER BY "GDP per capita" DESC;

-- @region_income [Country GDP per capita by region in the chosen year, constant 2015 US$]
-- box { x: "region", y: "GDP per capita", orientation: "horizontal", yFormat: "$,.0f" }
SELECT c.region, round(d.value, 0) AS "GDP per capita"
FROM google.world_bank_wdi.indicators_data d
JOIN google.world_bank_wdi.country_summary c USING (country_code)
WHERE d.indicator_code = 'NY.GDP.PCAP.KD' AND d.year = {{year}}
  AND c.region IS NOT NULL
ORDER BY c.region;

/* md
**Try next:** drag the year slider to 1960, 1980, and 2019 to watch East Asia overtake Latin America, or swap `NY.GDP.PCAP.KD` for `NY.GDP.PCAP.PP.KD` from 1990 on to adjust for local prices.

Data: [World Bank World Development Indicators](https://datacatalog.worldbank.org/search/dataset/0037712), published as public Iceberg tables.
*/
;
