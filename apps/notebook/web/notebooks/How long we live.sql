/* md
# How long we live

In 1960, a newborn in the world could expect to live **52.6 years**. By 2019 that figure had reached **72.7 years**: twenty extra years of life added in a single human lifetime. This notebook reads **3.17 million** health and population records from the World Bank across 217 countries and 48 regional and income groups, from 1960 to 2020.

Run a cell with *Ctrl* or *Cmd* and *Enter*, edit any query, or switch to **App** at the top to see the story without the SQL.
*/
;

-- @headline [The world in 2019, compared with 1960]
-- metric { y: ["life expectancy, years", "years added since 1960", "births per woman", "under-5 deaths per 1,000"] }
SELECT round(first(value) FILTER (indicator_code = 'SP.DYN.LE00.IN' AND year = 2019), 1)
         AS "life expectancy, years",
       round(first(value) FILTER (indicator_code = 'SP.DYN.LE00.IN' AND year = 2019)
         - first(value) FILTER (indicator_code = 'SP.DYN.LE00.IN' AND year = 1960), 1)
         AS "years added since 1960",
       round(first(value) FILTER (indicator_code = 'SP.DYN.TFRT.IN' AND year = 2019), 2)
         AS "births per woman",
       round(first(value) FILTER (indicator_code = 'SH.DYN.MORT' AND year = 2019), 1)
         AS "under-5 deaths per 1,000"
FROM google.world_bank_health_population.health_nutrition_population
WHERE country_code = 'WLD' AND year IN (1960, 2019)
  AND indicator_code IN ('SP.DYN.LE00.IN', 'SP.DYN.TFRT.IN', 'SH.DYN.MORT');

/* md
## 1. The gap between richest and poorest is closing

The table holds both countries and 48 aggregate groups such as *World* and *High income* (which have no `region` in `country_summary`). Plotting the four World Bank income groups shows **the gap between richest and poorest shrinking from 29.1 years in 1960 to 17.2 years in 2019**.

Low-income countries stalled through the 1990s and then climbed faster than anyone else in the 2000s. The year 2020 has only three life expectancy rows in this dataset, so the curves stop at 2019.
*/
;

-- @income_gap [Life expectancy at birth by income group, years, 1960 to 2019]
-- line { x: "year", y: "years", color: "group", yLabel: "Years" }
SELECT make_date(h.year, 1, 1) AS year, c.short_name AS "group", round(h.value, 2) AS years
FROM google.world_bank_health_population.health_nutrition_population h
JOIN google.world_bank_health_population.country_summary c USING (country_code)
WHERE h.indicator_code = 'SP.DYN.LE00.IN'
  AND h.country_code IN ('HIC', 'UMC', 'WLD', 'LMC', 'LIC')
  AND h.year <= 2019
ORDER BY h.year, c.short_name;

/* md
Break the gain into decades by region and the turning points stand out. **East Asia & Pacific added 11.3 years in the 1960s alone.** Sub-Saharan Africa nearly froze in the 1990s (+0.24 years) and then led the world in the 2000s (+6.28) and 2010s (+4.90), while North America slowed to +0.31 years in the 2010s.
*/
;

-- @decade_gains [Life expectancy years gained per decade, by region]
-- heatmap { x: "decade", y: "region", value: "years gained" }
WITH pts AS (
  SELECT c.short_name AS region, h.year, h.value
  FROM google.world_bank_health_population.health_nutrition_population h
  JOIN google.world_bank_health_population.country_summary c USING (country_code)
  WHERE h.indicator_code = 'SP.DYN.LE00.IN'
    AND h.country_code IN ('EAS', 'ECS', 'LCN', 'MEA', 'NAC', 'SAS', 'SSF')
    AND h.year IN (1960, 1970, 1980, 1990, 2000, 2010, 2019)
), diffs AS (
  SELECT region,
         lag(year) OVER (PARTITION BY region ORDER BY year) || 's' AS decade,
         round(value - lag(value) OVER (PARTITION BY region ORDER BY year), 2)
           AS "years gained"
  FROM pts
)
SELECT region, decade, "years gained"
FROM diffs
WHERE decade IS NOT NULL
ORDER BY region, decade;

/* md
## 2. Inside every region, wide spans

Regional averages hide huge differences between neighbors. Filtering `region IS NOT NULL` leaves out the aggregates so only countries enter the comparison. **Sub-Saharan Africa and East Asia & Pacific each span more than 20 years** from their lowest to highest country in 2019: Central African Republic (53.3) to Mauritius (74.2), and Papua New Guinea (64.5) to Hong Kong SAR, China (85.1).
*/
;

-- @region_ranges [Shortest to longest country life expectancy by region, 2019]
-- range { x: "low", xEnd: "high", y: "region", label: "span", xLabel: "Years" }
SELECT c.region,
       round(min(h.value), 1) AS low,
       round(max(h.value), 1) AS high,
       arg_min(c.short_name, h.value) || ' to ' || arg_max(c.short_name, h.value) AS span
FROM google.world_bank_health_population.health_nutrition_population h
JOIN google.world_bank_health_population.country_summary c USING (country_code)
WHERE h.indicator_code = 'SP.DYN.LE00.IN' AND h.year = 2019
  AND h.value > 10 AND c.region IS NOT NULL
GROUP BY ALL
ORDER BY high DESC;

/* md
Between 1960 and 2019, every country with both years on record gained ground, but the pace varied by a factor of twelve. **Maldives gained 41.6 years** (from 37.3 to 78.9), followed by Bhutan (+37.3) and Yemen (+36.2). At the other end, former Soviet and Eastern European states sit beside Lesotho at single-digit gains, starting higher in 1960 and losing years in the 1990s.
*/
;

-- @biggest_movers [Six largest and six smallest life expectancy gains, 1960 to 2019]
-- bar { x: "country", y: "years gained", sort: "none", labels: "years gained" }
WITH pairs AS (
  SELECT c.short_name AS country,
         first(h.value) FILTER (h.year = 1960) AS le_1960,
         first(h.value) FILTER (h.year = 2019) AS le_2019
  FROM google.world_bank_health_population.health_nutrition_population h
  JOIN google.world_bank_health_population.country_summary c USING (country_code)
  WHERE h.indicator_code = 'SP.DYN.LE00.IN' AND h.year IN (1960, 2019)
    AND h.value > 10 AND c.region IS NOT NULL
  GROUP BY ALL
  HAVING le_1960 IS NOT NULL AND le_2019 IS NOT NULL
)
SELECT country, round(le_2019 - le_1960, 1) AS "years gained"
FROM pairs
QUALIFY row_number() OVER (ORDER BY le_2019 - le_1960 DESC) <= 6
     OR row_number() OVER (ORDER BY le_2019 - le_1960 ASC) <= 6
ORDER BY "years gained" DESC;

/* md
## 3. Collapses, recoveries, and a table bug

Individual countries do not climb in straight lines. **Cambodia plunged to 18.9 years in 1977** under the Khmer Rouge, and **Rwanda fell to 26.2 years in 1993** around the genocide; both recovered to nearly 70 years by 2019. Across southern Africa, the HIV/AIDS epidemic erased up to two decades of progress in Eswatini (42.5 in 2005), Zimbabwe (43.1 in 2004), and Botswana (50.2 in 2002) before antiretroviral treatment bent the curves back up.
*/
;

-- @collapses [Five collapses and recoveries in life expectancy, 1960 to 2019]
-- line { x: "year", y: "years", color: "country", yLabel: "Years" }
SELECT make_date(h.year, 1, 1) AS year, c.short_name AS country, round(h.value, 1) AS years
FROM google.world_bank_health_population.health_nutrition_population h
JOIN google.world_bank_health_population.country_summary c USING (country_code)
WHERE h.indicator_code = 'SP.DYN.LE00.IN' AND h.value > 10 AND h.year <= 2019
  AND h.country_code IN ('KHM', 'RWA', 'SWZ', 'ZWE', 'BWA')
ORDER BY h.year, country;

/* md
Notice the `value > 10` filter above. Without it, countries like Israel (1997), the Netherlands (1991), and France (1984) appear to collapse to a life expectancy of **exactly 1.0 year**. A quick audit shows why: **1,601,457 of the table's 3,174,996 rows equal 1.0, and there are zero other whole numbers anywhere in the table**. It looks like every exact integer value (including every zero) was replaced by 1.0 during table loading, so rates rounded to one decimal place lose roughly a tenth of their rows to `1.0`.
*/
;

-- @whole_number_bug [Rows equal to 1.0 vs other whole numbers in key indicators]
SELECT h.indicator_code AS code, s.indicator_name AS indicator,
       count(*) AS rows,
       count(*) FILTER (h.value = 1.0) AS "rows = 1.0",
       count(*) FILTER (h.value <> 1.0 AND h.value = floor(h.value)) AS "other integers"
FROM google.world_bank_health_population.health_nutrition_population h
JOIN google.world_bank_health_population.series_summary s
  ON h.indicator_code = s.series_code
WHERE h.indicator_code IN (
  'SP.DYN.LE00.IN', 'SP.DYN.LE00.FE.IN', 'SP.DYN.LE00.MA.IN',
  'SH.DYN.MORT', 'SP.DYN.TFRT.IN', 'SH.MED.BEDS.ZS', 'SH.MED.PHYS.ZS'
)
GROUP BY ALL
ORDER BY "rows = 1.0" DESC;

/* md
## 4. Children survive, families shrink

Two shifts run underneath those added years. First, **under-5 mortality in low-income countries dropped from 182.5 deaths per 1,000 live births in 1990 to 67.6 in 2019**. Excluding the `1.0` sentinel rows keeps the aggregate lines clean (otherwise World 1990 drops to 1.0).
*/
;

-- @child_mortality [Under-5 mortality by income group, deaths per 1,000 live births]
-- line { x: "year", y: "deaths per 1,000", color: "group", yLabel: "Deaths per 1,000" }
SELECT make_date(h.year, 1, 1) AS year, c.short_name AS "group",
       round(h.value, 1) AS "deaths per 1,000"
FROM google.world_bank_health_population.health_nutrition_population h
JOIN google.world_bank_health_population.country_summary c USING (country_code)
WHERE h.indicator_code = 'SH.DYN.MORT' AND h.value <> 1.0
  AND h.country_code IN ('LIC', 'LMC', 'WLD', 'UMC', 'HIC')
  AND h.year BETWEEN 1990 AND 2019
ORDER BY h.year, c.short_name;

/* md
Second, families got smaller almost everywhere. In 1960 the median country had **6.25 births per woman**, and high-fertility countries clustered near seven. By 2019 **the median country sat at 2.18**, just above the replacement level of 2.1, while South Korea dropped to 0.92.
*/
;

-- @fertility_box [Births per woman across countries, by decade]
-- box { x: "year", y: "births per woman", yLabel: "Births per woman", references: [{ axis: "y", value: 2.1, label: "2.1 replacement" }] }
SELECT h.year::varchar AS year, round(h.value, 2) AS "births per woman"
FROM google.world_bank_health_population.health_nutrition_population h
JOIN google.world_bank_health_population.country_summary c USING (country_code)
WHERE h.indicator_code = 'SP.DYN.TFRT.IN' AND h.value <> 1.0
  AND h.year IN (1960, 1970, 1980, 1990, 2000, 2010, 2019)
  AND c.region IS NOT NULL
ORDER BY h.year;

/* md
## 5. Doctors, beds, and the gender gap

More doctors go hand in hand with longer lives, up to a point. Taking each country's latest reading since 2010 (recent years are sparse: 2019 has no physician rows at all), **life expectancy jumps steeply as countries move from 0.1 to 2 physicians per 1,000 people**, then flattens out. Cuba leads the world at 8.42 physicians per 1,000 people (life expectancy 78.8), while Japan reaches 84.4 years with 2.4 physicians and 13.0 hospital beds per 1,000.
*/
;

-- @doctors_life [Physicians per 1,000 people vs life expectancy, latest year since 2010]
-- scatter { x: "physicians per 1,000", y: "life expectancy", color: "region", xLabel: "Physicians per 1,000 people", yLabel: "Years" }
WITH latest AS (
  SELECT h.country_code, c.short_name, c.region,
         arg_max(h.value, h.year) FILTER (
           h.indicator_code = 'SH.MED.PHYS.ZS' AND h.value <> 1.0
         ) AS phys,
         arg_max(h.value, h.year) FILTER (
           h.indicator_code = 'SH.MED.BEDS.ZS' AND h.value <> 1.0
         ) AS beds,
         arg_max(h.value, h.year) FILTER (
           h.indicator_code = 'SP.DYN.LE00.IN' AND h.value > 10
         ) AS le
  FROM google.world_bank_health_population.health_nutrition_population h
  JOIN google.world_bank_health_population.country_summary c USING (country_code)
  WHERE h.indicator_code IN ('SH.MED.PHYS.ZS', 'SH.MED.BEDS.ZS', 'SP.DYN.LE00.IN')
    AND h.year >= 2010 AND c.region IS NOT NULL
  GROUP BY ALL
)
SELECT short_name AS country, region,
       round(phys, 2) AS "physicians per 1,000",
       round(le, 1) AS "life expectancy",
       round(beds, 1) AS "hospital beds per 1,000"
FROM latest
WHERE phys IS NOT NULL AND le IS NOT NULL
ORDER BY phys;

/* md
Across the entire 2019 snapshot, **women outlived men in every country on record** (after removing the `1.0` glitches). The gap is widest in Syria (10.2 years), Belarus (10.1), Ukraine (10.1), and Russia (9.9), and narrowest in Bhutan (0.8) and West Africa. Historically, men outlived women in only five countries in this dataset, all before 1992: Bangladesh, Maldives, India, Iraq, and Iran.
*/
;

-- @women_gap [Extra years women live over men, by region, 2019]
-- violin { x: "region", y: "extra years", orientation: "horizontal", yLabel: "Female minus male years" }
WITH pairs AS (
  SELECT h.country_code, c.short_name AS country, c.region,
         first(h.value) FILTER (h.indicator_code = 'SP.DYN.LE00.FE.IN') AS fe,
         first(h.value) FILTER (h.indicator_code = 'SP.DYN.LE00.MA.IN') AS ma
  FROM google.world_bank_health_population.health_nutrition_population h
  JOIN google.world_bank_health_population.country_summary c USING (country_code)
  WHERE h.indicator_code IN ('SP.DYN.LE00.FE.IN', 'SP.DYN.LE00.MA.IN')
    AND h.year = 2019 AND h.value > 10 AND c.region IS NOT NULL
  GROUP BY ALL
)
SELECT country, region, round(fe - ma, 2) AS "extra years"
FROM pairs
WHERE fe IS NOT NULL AND ma IS NOT NULL
ORDER BY "extra years" DESC;

/* md
## 6. How a country ages, and where its numbers come from

Pick a country below to see how longer lives and smaller families reshape its population pyramid from 1960 to 2019. In **Japan**, girls under 5 fell from 8.2% of the female population to 3.7%, while women 80 and older grew twelvefold from 0.9% to 10.9%. Switch to **Nigeria** and the pyramid stays a broad triangle.
*/
;

/* input
name: country
label: Country
type: dropdown
options: [Japan, Nigeria, Brazil, China, India, United States, Germany, Rwanda, Korea, Sweden, Maldives, Cuba]
default: Japan
*/
;

-- @age_pyramid [Female population by age group, 1960 vs 2019 (% of women)]
-- bar { x: "age group", y: ["1960", "2019"], sort: "none", stacked: false, yLabel: "Percent of female population" }
SELECT CASE
         WHEN h.indicator_code = 'SP.POP.80UP.FE.5Y' THEN '80+'
         ELSE substr(h.indicator_code, 8, 2) || '-' || substr(h.indicator_code, 10, 2)
       END AS "age group",
       round(first(h.value) FILTER (h.year = 1960), 2) AS "1960",
       round(first(h.value) FILTER (h.year = 2019), 2) AS "2019"
FROM google.world_bank_health_population.health_nutrition_population h
JOIN google.world_bank_health_population.country_summary c USING (country_code)
WHERE c.short_name = {{country}} AND h.year IN (1960, 2019)
  AND (h.indicator_code LIKE 'SP.POP.____.FE.5Y'
       OR h.indicator_code = 'SP.POP.80UP.FE.5Y')
GROUP BY ALL
ORDER BY "age group";

/* md
World Bank numbers do not all come from the same place: some are census counts, others are modeled UN estimates, and several series are interpolated between five-year revisions. Joining `series_summary`, `country_series_definitions`, and `series_times` shows **what each indicator measures and where the selected country's latest figure comes from**.
*/
;

-- @country_sources [Definitions and footnotes for the selected country]
WITH latest AS (
  SELECT h.country_code, h.indicator_code,
         max(h.year) AS latest_year,
         round(arg_max(h.value, h.year), 2) AS latest_value
  FROM google.world_bank_health_population.health_nutrition_population h
  JOIN google.world_bank_health_population.country_summary c USING (country_code)
  WHERE c.short_name = {{country}} AND h.value <> 1.0
    AND h.indicator_code IN (
      'SP.DYN.LE00.IN', 'SP.DYN.TFRT.IN', 'SH.DYN.MORT',
      'SH.MED.PHYS.ZS', 'SP.DYN.TO65.FE.ZS', 'SP.DYN.AMRT.MA'
    )
  GROUP BY ALL
)
SELECT s.indicator_name AS indicator,
       l.latest_year AS year,
       l.latest_value AS value,
       coalesce(d.description, s.source) AS "country source",
       coalesce(t.description, 'Annual or latest reported') AS "period footnote",
       left(s.long_definition, 140) AS definition
FROM latest l
JOIN google.world_bank_health_population.series_summary s
  ON l.indicator_code = s.series_code
LEFT JOIN google.world_bank_health_population.country_series_definitions d
  ON l.indicator_code = d.series_code AND l.country_code = d.country_code
LEFT JOIN google.world_bank_health_population.series_times t
  ON l.indicator_code = t.series_code AND l.latest_year = t.year
ORDER BY s.series_code;

/* md
**Try next:** switch the country dropdown to Nigeria, China, or Rwanda, or remove `AND h.value > 10` in the collapses chart to watch the `1.0` table bug appear.

Data: [World Bank Health Nutrition and Population Statistics](https://datacatalog.worldbank.org/search/dataset/0037652), published as public Iceberg tables.
*/
;
