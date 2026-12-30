# Heavy queries over Google's public tables

`heavy.py` runs 14 queries over the tables of [packaging/cloudflare](../../packaging/cloudflare/README.md): joins of the Stack Overflow tables, groupings by nearly unique keys, exact quantiles, windows, text search, and full scans of OpenStreetMap and the NYC taxi trips.

```sh
python tests/public-tables/heavy.py https://iceblood-serve.<account>.workers.dev token-file out.json
```

`duckflight/` is the same container for DuckDB with [duckflight](https://github.com/sidequery/duckflight-extension): `serve.py` attaches the same catalog and starts the HTTP listener. Deploy it like packaging/cloudflare and add `--duckflight` to `heavy.py`, which turns off duckflight's result cache for each query. `bunx wrangler delete` removes it.
