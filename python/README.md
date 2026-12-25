# iceblood

SQL over [Apache Iceberg](https://iceberg.apache.org) tables and Parquet, CSV, and JSON files, with results as Arrow, pandas, or Polars.
The [iceblood](https://github.com/nicosuave/iceblood) engine is part of the package.

```python
import iceblood

iceblood.sql("SELECT * FROM 's3://bucket/events/*.parquet' LIMIT 10")    # prints the rows at a prompt
df = iceblood.sql("SELECT region, sum(total) FROM shop.orders GROUP BY region").df()

with iceblood.connect() as conn:
    conn.sql("ATTACH 'warehouse' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog', TOKEN getenv('TOKEN'))")
    table = conn.sql("SELECT * FROM prod.shop.orders WHERE id > ?", [100]).arrow()
```

See the [documentation](https://github.com/nicosuave/iceblood/blob/main/docs/python.md).
