# dbt-iceblood

The [dbt](https://docs.getdbt.com) adapter for [iceblood](https://github.com/nicosuave/iceblood): models as [Apache Iceberg](https://iceberg.apache.org) tables and views, in a REST catalog, through a server, or in a folder.
The engine comes with the package, so there is no database to run.

```sh
pip install dbt-iceblood
```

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
          options:
            uri: https://catalog.example.com/api/catalog
            token: "{{ env_var('CATALOG_TOKEN') }}"
```

```sql
{{ config(materialized='incremental', unique_key='order_id', partitioned_by='month(placed_at)', sorted_by='customer_id') }}
SELECT * FROM {{ ref('stg_orders') }}
{% if is_incremental() %} WHERE placed_at > (SELECT max(placed_at) FROM {{ this }}) {% endif %}
```

- **Materializations**: tables, views, incremental models (`append`, `merge`, `delete+insert`, `microbatch`), snapshots, seeds, and ephemeral models
- **Iceberg**: partition transforms, sort orders, and table properties as model configs; tables are replaced in one commit
- **dbt**: tests, unit tests, contracts, `persist_docs`, `docs generate`, and source freshness from table metadata
- **Versions**: dbt Core 1.11 and 1.12, Python 3.10 or later

See the [documentation](https://github.com/nicosuave/iceblood/blob/main/docs/dbt.md).
