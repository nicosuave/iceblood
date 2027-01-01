/* md
# Meet the penguins

Three species of penguins live across three islands in Antarctica's Palmer Archipelago: Adelie, Chinstrap and Gentoo. Field researchers measured **344 birds** by hand, recording each bird's bill length, bill depth, flipper length, body mass, island and sex.

Because the table is small, you can run real statistics and machine learning straight in SQL: linear regression, Simpson's paradox, nearest-neighbor classification and unsupervised k-means clustering. Run any cell with *Ctrl* or *Cmd* and *Enter*, or press **App** at the top for the charts alone.
*/
;

-- @totals [The Palmer penguin table in five numbers]
-- metric { y: ["penguins", "species", "islands", "measured", "valid sex"] }
SELECT count(*) AS penguins,
       count(DISTINCT split_part(species, ' ', 1)) AS species,
       count(DISTINCT island) AS islands,
       count(body_mass_g) AS measured,
       count(*) FILTER (sex IN ('MALE', 'FEMALE')) AS "valid sex"
FROM google.ml_datasets.penguins;

/* md
Before modeling anything, look at the raw data. Species names arrive with full Latin titles and inconsistent capitalization (`Adelie Penguin (Pygoscelis adeliae)` versus `Gentoo penguin (Pygoscelis papua)`), so `split_part(species, ' ', 1)` trims them down to one word. **Two birds have all four body measurements missing**, and eleven have no valid sex (ten are `NULL` and one Gentoo on Biscoe is recorded as `.`).

## 1. Three islands, three neighborhoods

Geography alone separates two of the species completely. **Every Gentoo in the dataset lives on Biscoe Island, and every Chinstrap lives on Dream Island.** Only Adelie penguins appear on all three islands, and they have Torgersen to themselves.
*/
;

-- @islands [Penguins by island and species]
-- bar { x: "island", y: "penguins", color: "species" }
SELECT island, split_part(species, ' ', 1) AS species, count(*) AS penguins
FROM google.ml_datasets.penguins
GROUP BY ALL
ORDER BY island, species;

/* md
## 2. Flipper length predicts body weight

Bigger flippers carry heavier birds. Across all 342 measured penguins, flipper length and body mass move together closely (**r = 0.871**, with **75.9%** of the variation in weight explained by flipper length alone). Gentoo penguins sit cleanly in the upper right, averaging more than 5 kilograms.
*/
;

-- @flipper_mass [Body mass against flipper length, 342 measured penguins]
-- scatter { x: "flipper (mm)", y: "body mass (g)", color: "species" }
SELECT split_part(species, ' ', 1) AS species,
       flipper_length_mm AS "flipper (mm)",
       body_mass_g AS "body mass (g)"
FROM google.ml_datasets.penguins
WHERE flipper_length_mm IS NOT NULL;

/* md
SQL's `regr_` aggregate functions fit an ordinary least-squares line in one pass. Across the whole table, **each extra millimeter of flipper adds 49.7 grams** of body mass. Split by species, Gentoo climbs steeper (54.6 g/mm) than Adelie (32.8 g/mm) or Chinstrap (34.6 g/mm).
*/
;

-- @flipper_fit [Linear regression of body mass (g) on flipper length (mm)]
WITH clean AS (
  SELECT split_part(species, ' ', 1) AS species,
         flipper_length_mm AS fl, body_mass_g AS bm
  FROM google.ml_datasets.penguins
  WHERE flipper_length_mm IS NOT NULL
)
SELECT 'All penguins' AS "group", count(*) AS penguins,
       round(corr(fl, bm), 3) AS corr,
       round(regr_slope(bm, fl), 1) AS "slope (g/mm)",
       round(regr_intercept(bm, fl), 0) AS intercept,
       round(regr_r2(bm, fl), 3) AS r2
FROM clean
UNION ALL
SELECT species, count(*),
       round(corr(fl, bm), 3),
       round(regr_slope(bm, fl), 1),
       round(regr_intercept(bm, fl), 0),
       round(regr_r2(bm, fl), 3)
FROM clean
GROUP BY species
ORDER BY "group";

/* md
## 3. Simpson's paradox in the bill

Plot bill length against bill depth across all 342 birds and a puzzle appears. **Overall, longer bills look shallower (r = -0.235), yet inside every single species longer bills are deeper.** Gentoo penguins have long, slender bills while Adelies have short, stubby ones, so pooling the three species reverses the slope.
*/
;

-- @bill_paradox [Bill depth against bill length, 342 measured penguins]
-- scatter { x: "bill length (mm)", y: "bill depth (mm)", color: "species" }
SELECT split_part(species, ' ', 1) AS species,
       culmen_length_mm AS "bill length (mm)",
       culmen_depth_mm AS "bill depth (mm)"
FROM google.ml_datasets.penguins
WHERE culmen_length_mm IS NOT NULL;

-- @simpson_slopes [Bill length and depth correlation flips sign inside every species]
-- bar { x: "group", y: "correlation", sort: "none", labels: "correlation", references: [{ axis: "y", value: 0 }] }
WITH clean AS (
  SELECT split_part(species, ' ', 1) AS species,
         culmen_length_mm AS bl, culmen_depth_mm AS bd
  FROM google.ml_datasets.penguins
  WHERE culmen_length_mm IS NOT NULL
)
SELECT 'All penguins' AS "group",
       round(corr(bl, bd), 3) AS correlation,
       round(regr_slope(bd, bl), 3) AS "slope (mm/mm)"
FROM clean
UNION ALL
SELECT species,
       round(corr(bl, bd), 3),
       round(regr_slope(bd, bl), 3)
FROM clean
GROUP BY species
ORDER BY correlation;

/* md
A correlation matrix over all four body measurements captures the whole paradox at a glance: bill depth correlates negatively with bill length (-0.24), flipper length (-0.58) and body mass (-0.47) across the pooled sample, because Gentoo is both the heaviest species and the one with the shallowest bill.
*/
;

-- @corr_matrix [Overall correlation of the four body measurements]
-- correlation { fields: ["bill length", "bill depth", "flipper", "body mass"] }
SELECT culmen_length_mm AS "bill length",
       culmen_depth_mm AS "bill depth",
       flipper_length_mm AS flipper,
       body_mass_g AS "body mass"
FROM google.ml_datasets.penguins
WHERE culmen_length_mm IS NOT NULL;

/* md
## 4. Heavier males in every species

Filtering to the 333 birds with a recorded `MALE` or `FEMALE` label reveals clear size dimorphism in all three species. **Males outweigh females in every species**, with the largest gap in Gentoo (a median of 5,500 g versus 4,700 g) and the narrowest in Chinstrap (3,950 g versus 3,550 g).
*/
;

-- @mass_by_sex [Body mass distribution by species and sex, grams]
-- violin { x: "group", y: "body mass (g)" }
SELECT split_part(species, ' ', 1) || ' ' || left(sex, 1) AS "group",
       body_mass_g AS "body mass (g)"
FROM google.ml_datasets.penguins
WHERE sex IN ('MALE', 'FEMALE') AND body_mass_g IS NOT NULL
ORDER BY "group";

/* md
Before building a classifier, check how well a single feature already separates the groups. On bill length alone, an empirical cumulative distribution shows **94.7% of Adelie penguins fall below 43 mm**, compared with just 5.8% of Chinstraps and Gentoos.
*/
;

-- @bill_ecdf [Cumulative share of penguins by bill length, mm]
-- ecdf { x: "bill length (mm)", color: "species" }
SELECT split_part(species, ' ', 1) AS species,
       culmen_length_mm AS "bill length (mm)"
FROM google.ml_datasets.penguins
WHERE culmen_length_mm IS NOT NULL;

/* md
## 5. A nearest-neighbor classifier in plain SQL

Can SQL classify each penguin from its four measurements without any external library? Standardize each measurement to a z-score with window functions, join every bird to the other 341 birds, take the five closest with `list_distance` and `QUALIFY`, and let `mode` cast the majority vote. **Leave-one-out 5-NN classifies 337 of 342 penguins correctly (98.5%), including every single Gentoo (123 of 123).**
*/
;

-- @knn_confusion [Leave-one-out 5-NN confusion matrix, 342 penguins]
-- heatmap { x: "predicted", y: "actual", value: "penguins" }
WITH p AS (
  SELECT row_number() OVER () AS id,
         split_part(species, ' ', 1) AS species,
         (culmen_length_mm - avg(culmen_length_mm) OVER ())
           / stddev_pop(culmen_length_mm) OVER () AS bl,
         (culmen_depth_mm - avg(culmen_depth_mm) OVER ())
           / stddev_pop(culmen_depth_mm) OVER () AS bd,
         (flipper_length_mm - avg(flipper_length_mm) OVER ())
           / stddev_pop(flipper_length_mm) OVER () AS fl,
         (body_mass_g - avg(body_mass_g) OVER ())
           / stddev_pop(body_mass_g) OVER () AS bm
  FROM google.ml_datasets.penguins
  WHERE culmen_length_mm IS NOT NULL
), neighbors AS (
  SELECT a.id, a.species AS actual, b.species AS neighbor,
         list_distance([a.bl, a.bd, a.fl, a.bm], [b.bl, b.bd, b.fl, b.bm]) AS dist
  FROM p a JOIN p b ON a.id <> b.id
  QUALIFY row_number() OVER (PARTITION BY a.id ORDER BY dist) <= 5
), pred AS (
  SELECT id, actual, mode(neighbor) AS predicted
  FROM neighbors
  GROUP BY id, actual
)
SELECT actual, predicted, count(*) AS penguins
FROM pred
GROUP BY ALL
ORDER BY actual, predicted;

/* md
Only five birds fool the classifier: **four female Chinstraps with unusually short bills** (42.4 to 46.0 mm) that look like Adelies, and **one male Adelie on Torgersen with a 45.8 mm bill** that looks like a Chinstrap.
*/
;

-- @knn_misses [The five penguins misclassified by 5-NN]
WITH p AS (
  SELECT row_number() OVER () AS id,
         split_part(species, ' ', 1) AS species, island, sex,
         culmen_length_mm, culmen_depth_mm, flipper_length_mm, body_mass_g,
         (culmen_length_mm - avg(culmen_length_mm) OVER ())
           / stddev_pop(culmen_length_mm) OVER () AS bl,
         (culmen_depth_mm - avg(culmen_depth_mm) OVER ())
           / stddev_pop(culmen_depth_mm) OVER () AS bd,
         (flipper_length_mm - avg(flipper_length_mm) OVER ())
           / stddev_pop(flipper_length_mm) OVER () AS fl,
         (body_mass_g - avg(body_mass_g) OVER ())
           / stddev_pop(body_mass_g) OVER () AS bm
  FROM google.ml_datasets.penguins
  WHERE culmen_length_mm IS NOT NULL
), neighbors AS (
  SELECT a.id, a.species AS actual, a.island, a.sex,
         a.culmen_length_mm AS "bill length", a.culmen_depth_mm AS "bill depth",
         a.flipper_length_mm AS flipper, a.body_mass_g AS mass,
         b.species AS neighbor,
         list_distance([a.bl, a.bd, a.fl, a.bm], [b.bl, b.bd, b.fl, b.bm]) AS dist
  FROM p a JOIN p b ON a.id <> b.id
  QUALIFY row_number() OVER (PARTITION BY a.id ORDER BY dist) <= 5
), pred AS (
  SELECT id, actual, mode(neighbor) AS predicted, island, sex,
         "bill length", "bill depth", flipper, mass
  FROM neighbors
  GROUP BY id, actual, island, sex, "bill length", "bill depth", flipper, mass
)
SELECT actual, predicted, island, sex, "bill length", "bill depth", flipper, mass
FROM pred
WHERE actual <> predicted
ORDER BY actual, "bill length";

/* md
## 6. Discovering the species without labels

Now hide the species column completely. A recursive CTE runs twelve rounds of **k-means clustering** on standardized bill length, bill depth and flipper length, starting from three extreme birds (`arg_min` and `arg_max`) and recomputing centroids at each step. **Without seeing a single label, k-means recovers 332 of 342 species assignments (97.1%), separating every Gentoo into a pure cluster.**
*/
;

-- @kmeans [Unsupervised k-means clusters compared with true species]
-- bar { x: "cluster", y: "penguins", color: "species", sort: "none" }
WITH RECURSIVE pts AS (
  SELECT row_number() OVER (ORDER BY culmen_length_mm, culmen_depth_mm) AS id,
         split_part(species, ' ', 1) AS species,
         (culmen_length_mm - avg(culmen_length_mm) OVER ())
           / stddev_pop(culmen_length_mm) OVER () AS x1,
         (culmen_depth_mm - avg(culmen_depth_mm) OVER ())
           / stddev_pop(culmen_depth_mm) OVER () AS x2,
         (flipper_length_mm - avg(flipper_length_mm) OVER ())
           / stddev_pop(flipper_length_mm) OVER () AS x3
  FROM google.ml_datasets.penguins
  WHERE culmen_length_mm IS NOT NULL
), seeds AS (
  SELECT row_number() OVER (ORDER BY id) AS k, x1, x2, x3
  FROM pts
  WHERE id IN (
    (SELECT arg_min(id, x1) FROM pts),
    (SELECT arg_max(id, x1) FROM pts),
    (SELECT arg_min(id, x2) FROM pts)
  )
), centers(step, k, c1, c2, c3) AS (
  SELECT 0, k, x1, x2, x3 FROM seeds
  UNION ALL
  SELECT step + 1, k, avg(x1), avg(x2), avg(x3)
  FROM (
    SELECT c.step, c.k, p.x1, p.x2, p.x3
    FROM pts p JOIN centers c ON c.step < 12
    QUALIFY row_number() OVER (
      PARTITION BY p.id
      ORDER BY pow(p.x1 - c.c1, 2) + pow(p.x2 - c.c2, 2) + pow(p.x3 - c.c3, 2)
    ) = 1
  )
  GROUP BY step, k
), final AS (
  SELECT 'Cluster ' || c.k AS cluster, p.species
  FROM pts p JOIN centers c ON c.step = 12
  QUALIFY row_number() OVER (
    PARTITION BY p.id
    ORDER BY pow(p.x1 - c.c1, 2) + pow(p.x2 - c.c2, 2) + pow(p.x3 - c.c3, 2)
  ) = 1
)
SELECT cluster, species, count(*) AS penguins
FROM final
GROUP BY ALL
ORDER BY cluster, species;

/* md
## 7. Guess the species from a bill

Pick a bill length and bill depth below. Both cells find the closest real penguins in standardized bill space and let the nine nearest neighbors vote. Try **38 mm and 19 mm** for an Adelie, **50 mm and 19 mm** for a Chinstrap, or **48 mm and 14.5 mm** for a Gentoo.
*/
;

/* input
name: bill_length
label: Bill length (mm)
type: slider
min: 32
max: 60
step: 1
default: 45
*/
;

/* input
name: bill_depth
label: Bill depth (mm)
type: slider
min: 13
max: 22
step: 0.5
default: 17
*/
;

-- @guess_vote [Species votes among the 9 nearest penguins to your bill]
-- donut { x: "species", y: "neighbors" }
WITH scaled AS (
  SELECT split_part(species, ' ', 1) AS species,
         (culmen_length_mm - {{bill_length}})
           / stddev_pop(culmen_length_mm) OVER () AS d_len,
         (culmen_depth_mm - {{bill_depth}})
           / stddev_pop(culmen_depth_mm) OVER () AS d_dep
  FROM google.ml_datasets.penguins
  WHERE culmen_length_mm IS NOT NULL
), nearest AS (
  SELECT species
  FROM scaled
  ORDER BY d_len * d_len + d_dep * d_dep
  LIMIT 9
)
SELECT species, count(*) AS neighbors
FROM nearest
GROUP BY species
ORDER BY neighbors DESC;

-- @guess_neighbors [The 7 closest real penguins to your bill]
WITH scaled AS (
  SELECT split_part(species, ' ', 1) AS species, island, sex,
         culmen_length_mm AS "bill length", culmen_depth_mm AS "bill depth",
         flipper_length_mm AS flipper, body_mass_g AS mass,
         sqrt(
           pow((culmen_length_mm - {{bill_length}})
             / stddev_pop(culmen_length_mm) OVER (), 2)
           + pow((culmen_depth_mm - {{bill_depth}})
             / stddev_pop(culmen_depth_mm) OVER (), 2)
         ) AS distance
  FROM google.ml_datasets.penguins
  WHERE culmen_length_mm IS NOT NULL
)
SELECT species, island, coalesce(sex, 'unknown') AS sex,
       "bill length", "bill depth", flipper, mass,
       round(distance, 2) AS distance
FROM scaled
ORDER BY distance
LIMIT 7;

/* md
**Try next:** add `body_mass_g` to the k-means CTE in Chapter 6 and see whether weight helps or hurts the clusters, or change `LIMIT 9` in the guesser to `1` or `15`.

Data: Palmer Station Antarctica LTER (Gorman, Williams and Fraser, 2014), published as an Iceberg table by Google.
*/
;
