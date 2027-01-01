/* md
# Fifty states compared

The American Community Survey asks millions of households about their work, their homes, their commutes, and what they earn. This table rolls the 2016 to 2020 survey up to **52 rows** (the 50 states, Washington, DC, and Puerto Rico) and **245 columns**.

Because the table identifies each row only by a numeric FIPS code (`geo_id`) without leading zeros, the queries below join it with the Census ZIP code table to bring in state names.

Run a cell with *Ctrl* or *Cmd* and *Enter*, change anything you like, or press **App** at the top to see the charts without the SQL.
*/
;

-- @totals [52 jurisdictions in four numbers, 2016 to 2020]
-- metric { y: ["people", "households", "median state income", "avg commute, min"] }
SELECT sum(total_pop)::bigint AS people,
       sum(households)::bigint AS households,
       round(median(median_income))::bigint AS "median state income",
       round(sum(aggregate_travel_time_to_work) / sum(commuters_16_over), 1)
         AS "avg commute, min"
FROM google.census_bureau_acs.state_2020_5yr;

/* md
## 1. Richer states pay more rent, with one surprise

Plot median household income against median monthly contract rent and almost every place lines up on a single diagonal (correlation **0.87**), from Puerto Rico ($21,058 and $383) to DC ($90,842 and $1,517).

**Florida** sits well above that line: its median income ($57,703) is below the middle of the country, yet its median rent ($1,068) rivals New England. Renters there spend **33.3%** of household income on rent, the highest share in the table. Notice that `median_rent` measures contract rent before utilities.
*/
;

-- @income_rent [Median household income vs monthly contract rent ($), 2016 to 2020]
-- scatter { x: "median income", y: "median rent", color: "region", labels: "code", xFormat: "$,.0f", yFormat: "$,.0f" }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code, state_name
  FROM google.geo_us_boundaries.zip_codes
)
SELECT s.state_code AS code,
       CASE WHEN s.state_code IN ('CT', 'MA', 'ME', 'NH', 'NJ', 'NY', 'PA', 'RI', 'VT')
              THEN 'Northeast'
            WHEN s.state_code IN ('IA', 'IL', 'IN', 'KS', 'MI', 'MN', 'MO', 'ND', 'NE',
                                  'OH', 'SD', 'WI')
              THEN 'Midwest'
            WHEN s.state_code IN ('AK', 'AZ', 'CA', 'CO', 'HI', 'ID', 'MT', 'NM', 'NV',
                                  'OR', 'UT', 'WA', 'WY')
              THEN 'West'
            WHEN s.state_code = 'PR' THEN 'Puerto Rico'
            ELSE 'South' END AS region,
       a.median_income::int AS "median income",
       a.median_rent::int AS "median rent",
       a.percent_income_spent_on_rent AS "rent share %"
FROM google.census_bureau_acs.state_2020_5yr a
JOIN states s USING (geo_id)
ORDER BY a.median_income DESC;

/* md
## 2. Two opposite ways to be unequal

The Gini index runs from 0 (every household earns the same) to 1 (one household earns everything). **Puerto Rico (0.545), DC (0.521), and New York (0.513)** lead the table, yet for opposite reasons: 26.4% of households in Puerto Rico earn under $10,000, while 19.8% in DC earn $200,000 or more.

At the other end, **Alaska (0.423) and Utah (0.424)** have the flattest income distributions in the country. `QUALIFY` keeps the six highest and six lowest in a single pass.
*/
;

-- @inequality [Income inequality (Gini index): highest 6 and lowest 6, 2016 to 2020]
-- bar { x: "state", y: "gini", sort: "none", yFormat: ".3f" }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code, state_name
  FROM google.geo_us_boundaries.zip_codes
)
SELECT CASE WHEN s.state_code = 'DC' THEN 'DC' ELSE s.state_name END AS state,
       round(a.gini_index, 3) AS gini,
       round(100.0 * a.income_less_10000 / a.households, 1) AS "under $10k %",
       round(100.0 * a.income_200000_or_more / a.households, 1) AS "$200k+ %"
FROM google.census_bureau_acs.state_2020_5yr a
JOIN states s USING (geo_id)
QUALIFY row_number() OVER (ORDER BY a.gini_index DESC) <= 6
  OR row_number() OVER (ORDER BY a.gini_index ASC) <= 6
ORDER BY a.gini_index DESC;

/* md
## 3. Where home prices stretch widest

A median hides how wide a housing market really is. Each bar below spans the lower quartile to the upper quartile of owner-occupied home values, in thousands of dollars, for the twelve priciest states.

**Maryland and New York share the exact same median ($325k)**, yet New York's middle half stretches from **$154k to $591k** while Maryland's runs from $218k to $470k. That $437k gap reflects two housing markets inside one state: upstate towns and New York City.
*/
;

-- @home_spread [Owner-occupied home values, 25th to 75th percentile ($k), top 12 by median]
-- range { x: "p25", xEnd: "p75", y: "state", label: "median", xFormat: "$,.0f" }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code, state_name
  FROM google.geo_us_boundaries.zip_codes
)
SELECT CASE WHEN s.state_code = 'DC' THEN 'DC' ELSE s.state_name END AS state,
       round(a.owner_occupied_housing_units_lower_value_quartile / 1000)::int AS p25,
       round(a.owner_occupied_housing_units_upper_value_quartile / 1000)::int AS p75,
       '$' || round(a.owner_occupied_housing_units_median_value / 1000)::int || 'k' AS median
FROM google.census_bureau_acs.state_2020_5yr a
JOIN states s USING (geo_id)
ORDER BY a.owner_occupied_housing_units_median_value DESC
LIMIT 12;

/* md
## 4. New York and DC live without cars

Only two places break out of the car-dependent pack: **DC (35.4%) and New York (29.0%)**, both roughly double or more than third-place Puerto Rico (15.3%). In Wyoming (3.8%) and Idaho (3.9%), almost every household owns at least one vehicle.

One trap to watch in this table: `no_cars` counts car-free households and sums cleanly with `one_car` through `four_more_cars` to `occupied_housing_units`. A nearly identical column, `no_car`, counts workers with no vehicle available instead of households.
*/
;

-- @cars [Households by cars owned (%): top 10 car-free places plus Idaho and Wyoming]
-- bar { x: "state", y: ["no cars", "one car", "two or more"], sort: "none", stacked: true }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code, state_name
  FROM google.geo_us_boundaries.zip_codes
)
SELECT CASE WHEN s.state_code = 'DC' THEN 'DC' ELSE s.state_name END AS state,
       round(100.0 * a.no_cars / a.occupied_housing_units, 1) AS "no cars",
       round(100.0 * a.one_car / a.occupied_housing_units, 1) AS "one car",
       round(100.0 * (a.two_cars + a.three_cars + a.four_more_cars)
         / a.occupied_housing_units, 1) AS "two or more"
FROM google.census_bureau_acs.state_2020_5yr a
JOIN states s USING (geo_id)
QUALIFY row_number() OVER (ORDER BY a.no_cars / a.occupied_housing_units DESC) <= 10
  OR row_number() OVER (ORDER BY a.no_cars / a.occupied_housing_units ASC) <= 2
ORDER BY "no cars" DESC;

/* md
## 5. Who worked from home, and who sat in traffic

Because this is a five-year average from 2016 to 2020, only one of its five years includes the 2020 shift to remote work. Still, **DC (12.3%) and Colorado (10.8%)** stand well above the national share of **7.2%**, marked as the target line on each bar, while **Mississippi (3.0%) and Puerto Rico (3.1%)** sit at less than half that rate.
*/
;

-- @wfh [Workers who worked at home (%) vs the 7.2% overall average, top 8 and bottom 4]
-- bullet { x: "state", y: "work at home %", target: "national %", sort: "none" }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code, state_name
  FROM google.geo_us_boundaries.zip_codes
), rates AS (
  SELECT CASE WHEN s.state_code = 'DC' THEN 'DC' ELSE s.state_name END AS state,
         round(100.0 * a.worked_at_home / a.workers_16_and_over, 1) AS wfh,
         round(100.0 * sum(a.worked_at_home) OVER ()
           / sum(a.workers_16_and_over) OVER (), 1) AS us_avg
  FROM google.census_bureau_acs.state_2020_5yr a
  JOIN states s USING (geo_id)
)
SELECT state, wfh AS "work at home %", us_avg AS "national %"
FROM rates
QUALIFY row_number() OVER (ORDER BY wfh DESC) <= 8
  OR row_number() OVER (ORDER BY wfh ASC) <= 4
ORDER BY wfh DESC;

/* md
For everyone who did commute, the gap between the East Coast and the Great Plains is stark. `UNPIVOT` turns ten commute-time columns into a heat map comparing the five longest-commute places (**New York averages 33.5 minutes**) with the five shortest (**South Dakota averages 17.3 minutes**).

In **Wyoming (32.2%) and South Dakota (28.9%)**, roughly three in ten commuters reach work in under 10 minutes. In **New York**, **17.9%** spend an hour or more each way (12.2% for 60 to 89 minutes and **5.7%** for 90 minutes or more).
*/
;

-- @commutes [Commute length distribution (% of commuters), 5 longest vs 5 shortest states]
-- heatmap { x: "minutes", y: "state", value: "percent" }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code, state_name
  FROM google.geo_us_boundaries.zip_codes
), picked AS (
  SELECT (CASE WHEN s.state_code = 'DC' THEN 'DC' ELSE s.state_name END)
           || ' (' || round(a.aggregate_travel_time_to_work / a.commuters_16_over, 1)::varchar
           || 'm)' AS state,
         round(a.aggregate_travel_time_to_work / a.commuters_16_over, 1) AS avg_min,
         a.commuters_16_over,
         a.commute_less_10_mins AS "01 <10",
         a.commute_10_14_mins AS "02 10-14",
         a.commute_15_19_mins AS "03 15-19",
         a.commute_20_24_mins AS "04 20-24",
         a.commute_25_29_mins AS "05 25-29",
         a.commute_30_34_mins AS "06 30-34",
         a.commute_35_44_mins AS "07 35-44",
         a.commute_45_59_mins AS "08 45-59",
         a.commute_60_89_mins AS "09 60-89",
         a.commute_90_more_mins AS "10 90+"
  FROM google.census_bureau_acs.state_2020_5yr a
  JOIN states s USING (geo_id)
  QUALIFY row_number() OVER (ORDER BY avg_min DESC) <= 5
    OR row_number() OVER (ORDER BY avg_min ASC) <= 5
), long AS (
  UNPIVOT picked
  ON COLUMNS(* EXCLUDE (state, avg_min, commuters_16_over))
  INTO NAME minutes VALUE n
)
SELECT state, minutes, round(100.0 * n / commuters_16_over, 1) AS percent
FROM long
ORDER BY avg_min DESC, minutes;

/* md
## 6. Utah against Maine: two ends of the age ladder

**Utah** is the youngest state in the country and **Maine** is the oldest. The table breaks every state's population into 46 `male_` and `female_` age columns (plus a redundant `male_45_to_64` subtotal that we exclude). `UNPIVOT` with `COLUMNS(...)` gathers all 46 into five-year bands.

The two curves cross in the early forties. **Almost a quarter of Utah residents (24.6%) are under 15**, compared with **15.3%** in Maine. In Maine the peak sits at ages **55 to 59 (8.0%)** and **60 to 64 (7.8%)**, and its share of residents 85 and older (2.6%) is more than double Utah's (1.2%).
*/
;

-- @age_pyramid [Share of population by 5-year age band (%): Utah vs Maine, 2016 to 2020]
-- area { x: "age", y: ["Utah", "Maine"], stacked: false, xLabel: "Age band start (years)" }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code
  FROM google.geo_us_boundaries.zip_codes
), raw AS (
  UNPIVOT (
    SELECT s.state_code, a.total_pop,
           COLUMNS('^(male|female)_(under_5|\d+_to_\d+|20|21|85_and_over)$')
    FROM google.census_bureau_acs.state_2020_5yr a
    JOIN states s USING (geo_id)
    WHERE s.state_code IN ('UT', 'ME')
  ) ON COLUMNS(* EXCLUDE (state_code, total_pop)) INTO NAME col VALUE n
), bands AS (
  SELECT state_code,
         CASE WHEN col LIKE '%under_5' THEN 0
              ELSE (regexp_extract(col, '(\d+)', 1)::int // 5) * 5 END AS age,
         100.0 * sum(n) / max(total_pop) AS pct
  FROM raw
  WHERE col <> 'male_45_to_64'
  GROUP BY state_code, age
)
SELECT age,
       round(sum(pct) FILTER (state_code = 'UT'), 2) AS "Utah",
       round(sum(pct) FILTER (state_code = 'ME'), 2) AS "Maine"
FROM bands
GROUP BY age
ORDER BY age;

/* md
## 7. Old roofs, new roofs, and a suspicious column

Half of DC's housing units were built in **1954 or earlier**, and half of New York's by **1957**. At the other extreme, half of **Nevada's** homes went up since **1994** and half of Arizona's since **1990**.

Look closely at the third column, though. `housing_built_1939_or_earlier` reports only **5.4%** for Massachusetts and **8.0%** for New York, even though half of Massachusetts homes predate 1961 and half of New York's predate 1957. **It looks like the table's pre-1939 column was shifted from a newer Census decade when the schema was mapped**, so `median_year_structure_built` is the reliable guide to housing age here.
*/
;

-- @housing_age [Median year built and reported pre-1939 share: oldest 6 and newest 6]
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_code, state_name
  FROM google.geo_us_boundaries.zip_codes
)
SELECT s.state_name AS state,
       a.median_year_structure_built::int AS "median year built",
       round(100.0 * a.housing_built_1939_or_earlier / a.housing_units, 1)
         AS "reported pre-1939 %",
       round(100.0 * a.vacant_housing_units / a.housing_units, 1) AS "vacant %"
FROM google.census_bureau_acs.state_2020_5yr a
JOIN states s USING (geo_id)
QUALIFY row_number() OVER (ORDER BY a.median_year_structure_built ASC, s.state_name) <= 6
  OR row_number() OVER (ORDER BY a.median_year_structure_built DESC, s.state_name) <= 6
ORDER BY "median year built" ASC, state;

/* md
## 8. What moves together across all 52 places

A correlation matrix puts nine state-level measures side by side without needing a join at all. **Median income moves tightly with rent (0.87), home values (0.78), college degrees (0.75), and working from home (0.67)**, and falls sharply with poverty (-0.75).

**Inequality (`gini`) barely tracks income (-0.26)** because both rich hubs (DC, New York, Connecticut) and lower-income places (Puerto Rico, Louisiana) sit at the top. Instead, `gini` moves with poverty (**0.67**), long commutes (**0.61**) and car-free households (**0.60**).
*/
;

-- @correlations [Pearson correlations across nine state measures, 52 jurisdictions]
-- correlation { fields: ["income", "rent", "home value", "degree %", "work home %", "commute min", "no cars %", "poverty %", "gini"] }
SELECT median_income AS income,
       median_rent AS rent,
       owner_occupied_housing_units_median_value AS "home value",
       100.0 * bachelors_degree_or_higher_25_64 / pop_25_64 AS "degree %",
       100.0 * worked_at_home / workers_16_and_over AS "work home %",
       aggregate_travel_time_to_work / commuters_16_over AS "commute min",
       100.0 * no_cars / occupied_housing_units AS "no cars %",
       100.0 * poverty / pop_determined_poverty_status AS "poverty %",
       gini_index AS gini
FROM google.census_bureau_acs.state_2020_5yr;

/* md
## 9. Compare any two states

Pick any two jurisdictions below to compare their key numbers against the 52-place median, and to trace their full household income distribution across all 16 Census income brackets. By default, **California** and **Texas** show how two large states can have very different tails: **13.3%** of California households earn $200,000 or more, against **7.8%** in Texas.
*/
;

/* input
name: state_a
label: First state
type: dropdown
options: [Alabama, Alaska, Arizona, Arkansas, California, Colorado, Connecticut, Delaware, District of Columbia, Florida, Georgia, Hawaii, Idaho, Illinois, Indiana, Iowa, Kansas, Kentucky, Louisiana, Maine, Maryland, Massachusetts, Michigan, Minnesota, Mississippi, Missouri, Montana, Nebraska, Nevada, New Hampshire, New Jersey, New Mexico, New York, North Carolina, North Dakota, Ohio, Oklahoma, Oregon, Pennsylvania, Puerto Rico, Rhode Island, South Carolina, South Dakota, Tennessee, Texas, Utah, Vermont, Virginia, Washington, West Virginia, Wisconsin, Wyoming]
default: California
*/
;

/* input
name: state_b
label: Second state
type: dropdown
options: [Alabama, Alaska, Arizona, Arkansas, California, Colorado, Connecticut, Delaware, District of Columbia, Florida, Georgia, Hawaii, Idaho, Illinois, Indiana, Iowa, Kansas, Kentucky, Louisiana, Maine, Maryland, Massachusetts, Michigan, Minnesota, Mississippi, Missouri, Montana, Nebraska, Nevada, New Hampshire, New Jersey, New Mexico, New York, North Carolina, North Dakota, Ohio, Oklahoma, Oregon, Pennsylvania, Puerto Rico, Rhode Island, South Carolina, South Dakota, Tennessee, Texas, Utah, Vermont, Virginia, Washington, West Virginia, Wisconsin, Wyoming]
default: Texas
*/
;

-- @compare_income [Household income distribution (% of households), two chosen states]
-- line { x: "bracket", y: "percent", color: "state" }
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_name
  FROM google.geo_us_boundaries.zip_codes
), picked AS (
  SELECT s.state_name AS state, a.households,
         a.income_less_10000 AS "01 <$10k",
         a.income_10000_14999 AS "02 $10-15k",
         a.income_15000_19999 AS "03 $15-20k",
         a.income_20000_24999 AS "04 $20-25k",
         a.income_25000_29999 AS "05 $25-30k",
         a.income_30000_34999 AS "06 $30-35k",
         a.income_35000_39999 AS "07 $35-40k",
         a.income_40000_44999 AS "08 $40-45k",
         a.income_45000_49999 AS "09 $45-50k",
         a.income_50000_59999 AS "10 $50-60k",
         a.income_60000_74999 AS "11 $60-75k",
         a.income_75000_99999 AS "12 $75-100k",
         a.income_100000_124999 AS "13 $100-125k",
         a.income_125000_149999 AS "14 $125-150k",
         a.income_150000_199999 AS "15 $150-200k",
         a.income_200000_or_more AS "16 $200k+"
  FROM google.census_bureau_acs.state_2020_5yr a
  JOIN states s USING (geo_id)
  WHERE s.state_name IN ({{state_a}}, {{state_b}})
), long AS (
  UNPIVOT picked
  ON COLUMNS(* EXCLUDE (state, households))
  INTO NAME bracket VALUE n
)
SELECT state, bracket, round(100.0 * n / households, 1) AS percent
FROM long
ORDER BY bracket, state;

-- @compare_table [Side-by-side profile of the two chosen states against the 52-place median]
WITH states AS (
  SELECT DISTINCT ltrim(state_fips_code, '0') AS geo_id, state_name
  FROM google.geo_us_boundaries.zip_codes
), all_st AS (
  SELECT s.state_name AS state,
         round(a.total_pop / 1e6, 2) AS "pop (M)",
         a.median_income::int AS "income ($)",
         a.median_rent::int AS "rent ($)",
         round(a.owner_occupied_housing_units_median_value / 1000)::int AS "home ($k)",
         round(a.gini_index, 3) AS gini,
         a.median_age AS "median age",
         round(100.0 * a.bachelors_degree_or_higher_25_64 / a.pop_25_64, 1) AS "degree %",
         round(100.0 * a.worked_at_home / a.workers_16_and_over, 1) AS "work home %",
         round(100.0 * a.no_cars / a.occupied_housing_units, 1) AS "no cars %",
         round(a.aggregate_travel_time_to_work / a.commuters_16_over, 1) AS "commute min"
  FROM google.census_bureau_acs.state_2020_5yr a
  JOIN states s USING (geo_id)
)
SELECT * FROM all_st WHERE state IN ({{state_a}}, {{state_b}})
UNION ALL
SELECT '52-place median',
       round(median("pop (M)"), 2),
       round(median("income ($)"))::int,
       round(median("rent ($)"))::int,
       round(median("home ($k)"))::int,
       round(median(gini), 3),
       round(median("median age"), 1),
       round(median("degree %"), 1),
       round(median("work home %"), 1),
       round(median("no cars %"), 1),
       round(median("commute min"), 1)
FROM all_st
ORDER BY CASE WHEN state = {{state_a}} THEN 1 WHEN state = {{state_b}} THEN 2 ELSE 3 END;

/* md
**Try next:** compare District of Columbia with Puerto Rico in the dropdowns above, or swap `UT` and `ME` in the age chart for Florida and Alaska.

Data: [U.S. Census Bureau American Community Survey](https://www.census.gov/programs-surveys/acs) 2016 to 2020 5-year estimates and TIGER/Line ZIP Code Tabulation Areas, published as public Iceberg tables by Google.
*/
;
