# Refreshing tables ahead of the query

Whether a session or server should learn of a new snapshot before a query asks for it. A proposal, not built. Read in December 2026.

## Problem

A repeated query runs on the cached snapshot while the catalog is asked whether the table has changed ([I25](../research.md)). If it hasn't, the catalog answers 304 and the query costs no other metadata request. The first query after a commit instead waits for three requests in sequence: `loadTable`, the manifest list, and the manifests that the commit added. On a table with frequent commits that is the largest fixed cost left.

## Other engines

| Engine | Policy | Can return stale rows |
|---|---|---|
| StarRocks ([Iceberg catalog](https://docs.starrocks.io/docs/data_source/catalog/iceberg_catalog)) | Refreshes the metadata of catalogs in use in the background, on by default: every 10 minutes (`background_refresh_metadata_interval_millis`), until a day without access | Not stated on that page |
| DuckDB (`MAX_TABLE_STALENESS`) | Skips revalidation within a window the user sets | Yes |
| ClickHouse (`iceberg_metadata_staleness_ms`) | The same | Yes |

## Design

While no query runs, the engine asks the catalog for recently used tables with `If-None-Match`. If one has changed, it reads the new manifest list and manifests into the metadata cache.

The next query still asks the catalog itself. So reads stay linearizable, as now, and a refresh only makes a 304 likely. A refresh that is late, fails or is switched off costs time, never correctness.

| Bound | Value |
|---|---|
| Default | Off. One setting turns it on and gives the interval; 10 s is a good start |
| Tables | Read within the last 10 minutes, at most 16 |
| When | Never while a query runs, and a query that arrives cancels it |
| Refusals | After a 429 or 503 the interval doubles |
| Exit | Never delays the end of a session: what is on its way is dropped |
| Statistics | Counted apart from the queries' requests and bytes, in `--stats`, profiles and traces |

A query finds the new version unless it comes before the refresh that follows the commit, which is half an interval later on average. The refresh helps servers and long sessions. A process that runs one statement never gets to it.

## Cost on S3 Tables

- **Requests.** 360 per table and hour at 10 s, nearly all answered with 304.
- **Price.** The [pricing page](https://aws.amazon.com/s3/pricing/) gives $0.0004 per 1,000 GET requests of S3 Tables in an example, and doesn't say how `loadTable` is billed. In CloudTrail it appears as `GetTableMetadataLocation` and `GetObject` ([operations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-tables-integrating-open-source.html)). If it is billed as two GETs, that is $0.007 per table and day.
- **Limits.** The [quotas](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-tables-regions-quotas.html) name no request rate for `loadTable`, only for `PutRows`. So the interval has to follow refusals rather than a number.

## Alternatives

- **Events.** S3 Tables delivers CloudTrail management events, `UpdateTableMetadataLocation` among them, to EventBridge ([logging](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-tables-logging.html)). No polling, but it needs a rule, a queue and permissions in the user's account, and works for one catalog only.
- **A staleness window**, as DuckDB and ClickHouse have. It also saves the 304, but queries miss commits.
- **Fewer requests in sequence.** Helps every process, short ones included, so it comes first: load the changed table once ([#715](https://github.com/nicosuave/iceblood/pull/715)), and keep the file lists of unchanged manifests ([#673](https://github.com/nicosuave/iceblood/pull/673)).
