# Doubles, NaN included, against DuckDB

`check.py` asks iceblood and DuckDB the same random questions about doubles: comparisons, `IN`, `BETWEEN`, `CASE`,
`NULLIF`, `GREATEST`, lists and maps, over NaN, the infinities, both zeros and plain numbers. Each question is asked of
constants, which are computed ahead, and of columns. It also checks that the command line's CSV can be read back.

```sh
pip install duckdb==2.0.1
blood build iceblood.main -o /tmp/iceblood
python tests/reals/check.py /tmp/iceblood [seed]
```

It prints what differs and ends with 1 if anything does.
