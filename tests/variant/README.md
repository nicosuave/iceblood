# Checking variants and geometries against DuckDB

Each script takes the `iceblood` binary first and works under a temporary directory. They need
`pip install duckdb==2.0.1 pyarrow pyiceberg`. What they print as `DIFF` is a difference.

| Script | What it checks |
|---|---|
| `vars.py BIN [SEED]` | 57 kinds of queries over 70 random variants written in SQL |
| `geo.py BIN [SEED]` | The same for geometries, and what has to fail |
| `cols.py BIN [SEED] [ROWS]` | Variant columns of a table of three Parquet files, each shredded in its own random way, also inside a struct and a list |
| `more.py BIN` | Variants from ORC and Avro files, and as Arrow over HTTP |
| `vectors.py BIN DIR [-v]` | The shredded files in a checkout `DIR` of apache/parquet-testing, those that have to be refused included. `-v` shows every answer |

`tab.py` makes an Iceberg table over files that exist. `embed.py` makes the file inside
`pkg/lake/variant_tests.blood`.

`vars.py` shows differences that are on purpose: `to_json` keeps every digit of a decimal, grouping shows the plain
form of equal values, and an object with only an empty key prints as an object.
