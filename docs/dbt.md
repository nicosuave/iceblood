# dbt

The `dbt-iceblood` adapter builds [dbt](https://docs.getdbt.com) models as Iceberg tables and views. The engine is part of the installation and runs next to dbt, or dbt connects to [`iceblood serve`](server.md).

## Installation

```sh
pip install dbt-iceblood
dbt init shop
dbt debug
```

The first command also installs dbt Core and the engine. `dbt init` asks for the connection and writes the profile, `dbt debug` tests it.

| Requirement | Versions |
|---|---|
| dbt Core | 1.11, 1.12. dbt 2 loads only adapters that are compiled into it, see [current limitations](#current-limitations) |
| iceblood | 0.1.4 or later, installed with the adapter |
| Python | 3.10 or later |
| Platforms | Those of the [Python package](python.md#installation) |

## Profiles

A profile names the tables by exactly one of `attach`, `init`, `folder`, or `url`. `init` and `attach` can be combined.

### REST catalogs

```yaml
shop:
  target: dev
  outputs:
    dev:
      type: iceblood
      schema: dbt_dev
      threads: 4
      attach:
        - path: warehouse
          alias: lake
          options:                              # those of ATTACH
            uri: https://catalog.example.com/api/catalog
            token: "{{ env_var('CATALOG_TOKEN') }}"
```

With the catalogs of an existing [`init.sql`](storage.md):

```yaml
    prod:
      type: iceblood
      init: ~/.iceblood/init.sql
      database: lake                            # the alias in its ATTACH statement
      schema: analytics
      threads: 8
```

### Servers and folders

```yaml
    server:
      type: iceblood
      url: https://iceblood.internal:8123       # started with --allow-writes
      token: "{{ env_var('ICEBLOOD_TOKEN') }}"
      database: lake
      schema: analytics
      threads: 4
    local:
      type: iceblood
      folder: ./warehouse                       # tables without a catalog
      schema: dbt_dev
```

### Options

| Option | Default | Description |
|---|---|---|
| `schema` | required | Namespace that dbt builds in, created if it is missing |
| `database` (or `catalog`) | first `attach` alias; `iceberg` for a folder | Attached catalog that dbt builds in |
| `threads` | `1` | Models built at the same time |
| `attach` | none | Catalogs, each with `path` (the warehouse), `alias`, and the [options of `ATTACH`](storage.md#attach-and-create-secret-options) |
| `init` | none | Startup file with `ATTACH` and `CREATE SECRET` statements |
| `folder` | none | Directory, created if missing, or object-store URL of tables, as with [`--folder`](storage.md#table-name-resolution-and---folder-mode) |
| `url` | none | Address of a server |
| `secrets` | none | `CREATE SECRET` statements as mappings of options, with an optional `name` |
| `settings` | none | Session settings, as with `SET` |
| `memory`, `cache_memory` | 80% and 25% of RAM | [Memory limit](performance.md#memory) and data cache in MB, of all threads together |
| `workers` | available cores | Worker threads of each engine |
| `disk_cache`, `disk_cache_size`, `temp` | as in [Python](python.md#connections) | Disk cache and spill directory |
| `token`, `ca_file` | none | Access token of the server, and the CA certificate that its HTTPS certificate is checked against |
| `retry_seconds` | `300` | How long to repeat a request that a busy server turns away |

- **Engines**: An embedded profile runs one engine process per dbt thread and divides `memory` among them. Each one uses all cores, so more threads help most with models that wait for the catalog or object store.
- **Servers**: The server needs `--allow-writes`, and `--transactions` no smaller than `threads`. Catalogs, secrets, memory, and settings are the server's.
- **Keys**: Put them in environment variables with `env_var`. The adapter leaves `attach`, `secrets`, and `token` out of `dbt debug` and its logs.

## Materializations

| Materialization | How it is built |
|---|---|
| `table` | `CREATE OR REPLACE TABLE ... AS` in one commit. Readers see the old table until then, and its snapshots stay for [time travel](tables.md#time-travel-and-branching) |
| `view` | `CREATE OR REPLACE VIEW` |
| `incremental` | A table first, then one of the [strategies](#incremental-models) |
| `snapshot` | dbt's `timestamp` and `check` strategies through `MERGE`, `hard_deletes` included |
| `ephemeral` | A CTE in the models that use it |
| Seeds | Replaced in one transaction |

A model that changes between a table and a view drops the old object just before it creates the new one, since Iceberg catalogs can't replace one with the other atomically. Its query runs, or for a view is checked, before the drop.

## Table settings

<!-- not run: a dbt model -->
```sql
{{ config(
    materialized='table',
    partitioned_by=['month(placed_at)', 'bucket(16, customer_id)'],
    sorted_by=['customer_id', 'placed_at desc'],
    table_properties={'write.parquet.compression-codec': 'zstd'}
) }}
SELECT * FROM {{ ref('stg_orders') }}
```

| Config | Description |
|---|---|
| `partitioned_by` (or `partition_by`) | Columns and [partition transforms](tables.md#partition-transforms): `year`, `month`, `day`, `hour`, `bucket`, `truncate` |
| `sorted_by` (or `sort_by`) | Sorts the rows as they are written, and sets the table's sort order for other writers and for compaction |
| `table_properties` | Iceberg [table properties](tables.md#table-properties). `format-version` is one of them |

The settings apply when a table is created or replaced. For an incremental model that is there already, run `--full-refresh`.

## Incremental models

| `incremental_strategy` | Behavior |
|---|---|
| `append` | `INSERT`. The default without a `unique_key` |
| `merge` | `MERGE` on `unique_key`. The default with one. Takes `merge_update_columns`, `merge_exclude_columns`, and `incremental_predicates` |
| `delete+insert` | Deletes the rows with the new rows' `unique_key`, then inserts, in one transaction |
| `microbatch` | Replaces the batch's range of `event_time`, in one transaction. Batches can run concurrently |

- **Commits**: `append` and `merge` are a single statement without a temporary table, unless `on_schema_change` is `append_new_columns` or `sync_all_columns`.
- **Duplicates**: `MERGE` fails if two new rows match the same row of the table. Deduplicate them in the model, for example with `QUALIFY row_number() OVER (PARTITION BY id ORDER BY updated_at DESC) = 1`.
- **Conflicts**: A concurrent commit that changed the same rows makes the statement run again on the new snapshot. A transaction fails instead, and dbt reports the model as an error. See [concurrent writers](tables.md#concurrent-writers).
- **Schema changes**: `ignore`, `fail`, `append_new_columns`, and `sync_all_columns` change the table's schema, not its files.

## Tests, documentation, and freshness

- **Tests**: Generic, singular, and unit tests, and `store_failures`.
- **Contracts**: Column names and types are checked before the model runs. `not_null`, `check`, `unique`, and `primary_key` constraints become [constraints of the table](tables.md#constraints) when it is created or replaced, and iceblood enforces them on every write. A model that violates one fails and leaves the table as it was. The last three need iceblood 0.2; with an older engine dbt warns and leaves them out, as it does with `foreign_key` in any version.
- **Documentation**: `dbt docs generate` lists column types, comments, and row counts. `persist_docs` writes descriptions to the table's metadata, where other engines see them.
- **Source freshness**: Without a `loaded_at_field`, `dbt source freshness` takes the time of the table's last commit that changed rows. That reads metadata only.

## Current limitations

- **dbt 2**: Its adapters are compiled into the dbt binary, so it can't load this package.
- **Grants**: The `grants` config is an error. Permissions belong to the Iceberg catalog.
- **Models**: Python models, the dbt `materialized_view` materialization (iceblood itself supports SQL [materialized views](tables.md#materialized-views)), and models of type `function` aren't supported. `dbt clone` creates views, since Iceberg has no copies of tables that share files.
- **Transactions**: A model is one commit or one transaction, but statements in hooks and in `run-operation` commit one by one.
- **Servers**: A server has no temporary tables. Strategies that need one use a table called `<model>__dbt_tmp` in the same schema and drop it afterwards. `SET` in a `sql_header` isn't available.
- **Folders**: `dbt-iceblood` names tables without the database, `schema.table`. SQL written by hand should do the same, since iceblood 0.1 takes `iceberg.schema.table` only in some statements there. Tables and views in a folder in object storage can't be renamed, and those in a local folder only with iceblood 0.3 or later. One transaction can change only one of them.

The adapter runs dbt's own test suite for adapters. See [tests/dbt](../tests/dbt/README.md) for the results and what is left out.
