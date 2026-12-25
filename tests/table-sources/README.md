# Tables in other formats

`attach.py ICEBLOOD S3SIM` attaches a bucket of `read_listing` tables and checks names, nested schemas, names with special characters,
`SHOW TABLES` and `information_schema` over more than two pages of a listing, and errors. It fails if a statement sends more
requests than expected: reading an attached table lists nothing.

```sh
blood build iceblood.main --release -o iceblood && blood build s3sim_app.main --release -o s3sim
python3 attach.py ./iceblood ./s3sim
```

`widening.py ICEBLOOD` reads files that are older than their table's schema: integers, floating-point numbers, dates, and decimals that
were widened since, in every encoding and with and without nulls. Values, filters, groups, joins, and top-n are compared with DuckDB
(PyPI: `duckdb`, `pyarrow`). It takes about 15 seconds.

```sh
python3 widening.py ./iceblood
```
