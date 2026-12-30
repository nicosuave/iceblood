# Materialized views in engines that read Iceberg

As of 30 December 2026. What 14 engines do with materialized views over Iceberg tables: which rows a stale view returns, what they refresh incrementally, and how they store the result. From their documentation; no engine was run.

**In short**

- **Most serve old rows without saying so.** On a direct read, the AWS engines and Databricks return the last refresh. Snowflake's materialized views and Presto return current rows. Trino can do either, and serves old rows by default.
- **Incremental refresh over Iceberg is narrow.** Redshift and Glue cover `SUM`, `COUNT` and inner joins; Trino appended rows of one source. Snowflake's dynamic tables and Databricks go further, the latter over managed Iceberg only.
- **There is no accepted format.** The Iceberg specification for materialized views is a draft, and no page read says that one engine can refresh another's view.

Contents: [What follows for iceblood](#what-follows-for-iceblood) · [Comparison](#how-the-engines-compare) · [AWS engines](#aws-engines) · [What to take from the others](#what-to-take-from-the-others) · [The Iceberg specification](#the-iceberg-specification)

## What follows for iceblood

| Choice | Design | Closest engine |
| --- | --- | --- |
| Rows after a source changed | Current rows: source snapshot ids are compared at planning, and if one moved, the view's query runs live. `GRACE PERIOD` lets a view serve older rows | Presto by default; Trino once its grace period is over |
| Refresh | `REFRESH MATERIALIZED VIEW`, atomic, skipped if no source changed. Incremental for inserted, deleted and updated rows where that gives the same answer, otherwise full with the reason in the result | Databricks chooses by cost; Glue logs why a refresh was full |
| Storage | An Iceberg table plus a view, in the draft Iceberg format | None ships it yet; prototypes exist for Spark and Trino |
| Schedule | None inside iceblood; cron or dbt runs the refresh | Redshift is manual only, too |
| Rewriting other queries to use a view | Left out | Redshift leaves it out for Iceberg views |

- **Why current rows:** an engine that serves the last refresh returns wrong totals without a warning. Iceberg makes the check cheap, because the live query loads the same table metadata anyway.
- **The cost of that choice:** a stale view is as slow as its query until someone refreshes it. On a table that gets commits every minute, a view without a grace period rarely helps.

## How the engines compare

| Engine | Rows when a source has changed | Incremental refresh | Result stored as | Who starts a refresh | Rewrites other queries |
| --- | --- | --- | --- | --- | --- |
| [Redshift, Iceberg views](https://docs.aws.amazon.com/redshift/latest/dg/materialized-view-iceberg.md) | Last refresh | `SUM`, `COUNT`, inner joins | Iceberg | Manual only | No |
| [Glue](https://docs.aws.amazon.com/glue/latest/dg/materialized-views.html) and [EMR](https://docs.aws.amazon.com/emr/latest/ReleaseGuide/emr-spark-materialized-views.html) Spark | Last refresh | `SUM`, `COUNT`; filters and inner joins since Glue 6.1 | Iceberg | Manual, or a schedule of 10 minutes or more | Opt-in, only if the view is current |
| [Athena](https://docs.aws.amazon.com/athena/latest/ug/querying-iceberg-gdc-mv.html) | Last refresh | Reads only | Reads Glue's | Can't | Not documented |
| [Trino](https://trino.io/docs/current/connector/iceberg.html) | [Last refresh by default](https://trino.io/docs/current/sql/create-materialized-view.html). After `GRACE PERIOD`: live query or error | One source, filters and projections, appended rows | Iceberg | Manual | Not documented |
| [Presto](https://github.com/prestodb/presto/blob/master/presto-docs/src/main/sphinx/connector/iceberg.rst), experimental | Live query by default; can stitch fresh partitions to recomputed ones | Changed partitions, inserts only | Iceberg | Manual | Not checked |
| [Snowflake materialized view](https://docs.snowflake.com/en/user-guide/views-materialized) | Always current: adds newer rows from the source | Background upkeep; one source table, no joins | Snowflake | Automatic | Yes |
| [Snowflake dynamic Iceberg table](https://docs.snowflake.com/en/user-guide/dynamic-tables/create-iceberg) | Last refresh, within a target lag | [Wide](https://docs.snowflake.com/en/user-guide/dynamic-tables/supported-queries): joins, outer joins, most windows; Iceberg sources included | Iceberg | Target lag | Not documented |
| [BigQuery](https://docs.cloud.google.com/bigquery/docs/materialized-views-intro) | Current for incremental views; `max_staleness` allows older rows | A limited set of SQL; [Iceberg sources with limits](https://docs.cloud.google.com/bigquery/docs/materialized-views) | BigQuery | Automatic or manual | Yes |
| [Databricks](https://docs.databricks.com/views/materialized.html) | Last refresh | [Widest](https://docs.databricks.com/aws/en/ldp/incremental-refresh): outer joins, windows, chosen by cost. Managed Iceberg only | Delta; managed Iceberg in preview | Manual, schedule, or on update | Not documented |
| [Dremio](https://docs.dremio.com/dremio-cloud/admin/performance/how-reflections-work) | Reflections that are too stale are skipped | [By snapshot for appends, by partition otherwise](https://docs.dremio.com/dremio-cloud/admin/performance/manual-reflections/reflection-refresh) | Iceberg | Schedule, or when the table changes | Yes, its only documented use |
| [StarRocks](https://docs.starrocks.io/docs/using_starrocks/async_mv/use_cases/data_lake_query_acceleration_with_materialized_views/) | Not rewritten to a stale view, unless a tolerance is set | By partition; [by row since 4.1](https://github.com/StarRocks/starrocks/blob/main/docs/en/sql-reference/sql-statements/materialized_view/CREATE_MATERIALIZED_VIEW.md) for append-only Iceberg | StarRocks | Schedule or manual | Yes |
| [Doris](https://doris.apache.org/docs/4.x/query-acceleration/materialized-view/async-materialized-view/overview/) | Eventually consistent; `grace_period` for rewriting | By partition | Doris | Schedule or manual | Yes |
| [Hive, Cloudera](https://docs.cloudera.com/runtime/7.3.5/iceberg-how-to/topics/iceberg-materialized-view-rebuild.html) | A stale view isn't used for rewriting | Inserts only; a delete needs a full rebuild | Not checked | Automatic after inserts, else manual | Yes |
| [DuckDB with OpenIVM](https://github.com/ila/openivm), community extension | Last refresh | Wide: most aggregates, outer joins, windows | DuckDB or DuckLake; Iceberg not documented | Manual or schedule | Not documented |

"Last refresh" for Redshift, Athena, Databricks and OpenIVM is inferred: their pages describe stored rows and separate refreshes, but don't state what a stale read returns.

## AWS engines

AWS has two separate kinds of Iceberg materialized view, Redshift's and Glue's. Each can read the other's rows but not refresh them.

**Redshift**

- The definition and refresh state are kept in Glue, so any eligible cluster can refresh. Conflicting refreshes are settled by a conditional update.
- `MIN`, `MAX`, `AVG`, `DISTINCT`, outer joins, windows and subqueries force a full refresh. So does an expired source snapshot.
- Refused: Iceberg v3 sources, `ORDER BY`, `LIMIT`, `CURRENT_TIMESTAMP`, functions defined by users, and non-Iceberg sources.

**Glue and EMR Spark**

- Glue 6.1 and EMR 8.2 added filters and inner joins to incremental refresh [in December 2026](https://cloudchangelog.com/a/2026-12-iceberg-materialized-views-for-data-pipelines).
- A refresh becomes full if more than one source changed, too many rows changed, a v2 source was compacted, or the session time zone changed.
- Automatic rewriting requires a current view, computed by the same Spark version.
- Other materialized views can't be sources. Open source Spark doesn't have this SQL.
- Users can query a view without rights on its sources; the creator's role is checked instead.
- System-managed views, on S3 Tables only, let nobody but Glue write the data.

**Athena** treats Glue's views as ordinary Iceberg tables. It can't create, refresh or drop them.

iceblood should read both kinds the same way, since they are Iceberg tables in Glue. Untested.

## What to take from the others

- **Trino:** the SQL (`GRACE PERIOD`, `REFRESH`) and the freshness test by snapshot id. Its default grace period is infinite, so views serve old rows unless the clause is given. Views over `current_timestamp` or table functions have unknown freshness.
- **Presto:** partition stitching reads unchanged partitions from the view and recomputes the rest. That would make stale views fast without a refresh, for partitioned views.
- **BigQuery and Snowflake:** both add new source rows to stored results at query time. This is the best behavior for users and the hardest to build. It could follow incremental refresh, as it needs the same merge of old and new groups.
- **Dremio:** appends go by snapshot, updates and deletes by partition. Compaction doesn't break the first kind.
- **StarRocks:** strict incremental mode fails on updates instead of falling back. A fallback that says why it happened, as in Glue's event log, is kinder.
- **Glue:** it records the time zone, because the same query can give other rows in another zone. iceblood compares it as well.

Flink's [materialized tables](https://nightlies.apache.org/flink/flink-docs-master/docs/dev/table/materialized-table/overview) are refresh pipelines with a freshness target. Its page doesn't mention Iceberg. ClickHouse has [incremental and refreshable views](https://clickhouse.com/docs/concepts/best-practices/use-materialized-views.md), but no documentation was found of either on Iceberg tables.

## The Iceberg specification

There is no accepted standard yet. The [draft](https://github.com/apache/iceberg/pull/11041) went to a vote on November 16, 2026. A [report of November 25](https://dev.to/alexmercedcoder/apache-data-lakehouse-weekly-november-18-to-25-2026-5dd9) counted 14 votes in favor, none of them binding, and no result. The text wasn't in the main branch on December 30.

- **Format:** an Iceberg view whose version names a `storage-table`. Each refresh writes the source snapshot ids into that table's snapshot summary.
- **Freshness:** left to each engine. The draft describes both "refreshed recently" and "sources unchanged".
- **Risk of adopting it now:** field names may change, and a catalog may drop a field it doesn't know. Keeping a copy in the view's properties covers the second.
- **Benefit:** an engine that doesn't know the field sees an ordinary view and runs its query, provided it accepts the SQL dialect.

No page read says that one engine can refresh another's materialized view.
