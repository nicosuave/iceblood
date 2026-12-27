# Sharing tables with Spark

Spark 4.1 with Iceberg 1.12 and iceblood work on the same tables, through the REST catalog that Iceberg's own tests use
(`RESTCatalogServer`, over SQLite and local files). They need Java 17 or later, Maven, and
`pip install pyspark==4.1.4 duckdb==2.0.1 pyarrow`. The first run fetches the jars of `pom.xml` from Maven Central
into `$ICEBLOOD_TESTS/spark/jars`.

| Script | What it checks |
|---|---|
| `turns.py BIN [SEED [STEPS]]` | Eight tables of both format versions, partitioned in several ways, with Parquet, ORC and Avro files. In a random order Spark and iceblood insert, delete, update, merge, add and drop columns, change partitions, compact, expire, and make statistics. After each step both read the table and DuckDB, which got the same statements, says what should be there. On version 3 with variants, geometries, deletion vectors, and rows that have to keep their ids |
| `puffin.py BIN [SEED]` | iceblood's text and vector indexes while Spark writes, compacts, expires and removes orphans: same answers with and without them, and no file missing. Statistics of tables and partitions made by each have to be the same |

`lab.py` starts the catalog, Spark and DuckDB for both. With `LAB_CATALOG=postgres` Spark (`JdbcCatalog`) and iceblood use a catalog in PostgreSQL
directly instead, which needs what [../sql-catalog](../sql-catalog/README.md) needs. A run that finds a difference keeps its tables and says where.

What Spark can't do is left out: columns with defaults, geometries in Avro files, partition statistics in ORC, and
its batch reader on files with a shredded variant, which fails on Spark's own files too
(`read.parquet.vectorization.enabled` = `false` avoids it, and iceblood sets that on tables it makes with a variant).
Geometries need `spark.sql.geospatial.enabled` = `true`.
