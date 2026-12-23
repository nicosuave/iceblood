# Checks of the server from outside

They talk to a running `iceblood serve` with pyarrow, Polars and DuckDB. Linux only (`pgrep`, `/proc`), with `openssl`.

    pip install pyarrow polars duckdb pyiceberg[sql-sqlite] numpy
    blood build iceblood.main -o /tmp/iceblood
    python run.py /tmp/iceblood            # all of them, about two minutes
    python run.py /tmp/iceblood hard wide  # some of them

`run.py` makes the tables on first use (about 6 million rows, in `/tmp/iceblood-test-warehouse` or
`$ICEBLOOD_TEST_WAREHOUSE`), starts servers on ports 8123 and 8443, which must be free, and exits with 1 if a check fails.

| Script | What it checks |
|---|---|
| `make_tables.py` | Makes the two Iceberg tables with PyIceberg |
| `check.py` | Every type, over 1, 3 and 8 streams with each codec, against the Parquet file, read by pyarrow, Polars and DuckDB. Errors |
| `wide.py` | Numbers past 64 bits |
| `intervals.py` | Intervals alone and in lists, structs and maps |
| `params.py` | Query parameters of every type, wrong ones, and 300 requests with one bit flipped |
| `many_queries.py` | 9,800 small queries in a row and side by side, none refused |
| `cancel_joins.py` | Cancelling in the middle of large joins, within a second |
| `crash.py` | Engines killed while they send, and a client that leaves. With a crash build (below), crashes beside other queries |
| `hard.py` | Malformed requests, cancelling, 48 clients at once, HTTPS and tokens |
| `spill.py` | `--memory`: the same answer, and no files left after an engine or the server is killed. Starts its own servers |
| `perf.py` | Prints transfer speed for each codec and number of streams. Checks nothing |

Some of `hard.py` and `check.py` only prints answers for a person to read, such as those to malformed requests.

A crash build is one where a query can crash its engine on purpose. In `run` of `pkg/server/answer.blood`, before
`execute` is called, add this and never commit it:

    if text.contains("crash_now") {
        let empty: Vec<u64> = []
        let _ = empty[text.len()]
    }
