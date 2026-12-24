# Checks of vector search

They compare `iceblood` with DuckDB on the same Iceberg tables, or measure what the design in
[docs/research/vector-search.md](../../docs/research/vector-search.md) rests on. Python 3 with
`pip install duckdb==2.0.1 numpy pyarrow pyiceberg pyiceberg-core sqlalchemy`, and `faiss-cpu` for the `measure_` scripts.
`BIN` is a built `iceblood`, `LAKE` a directory for tables, and `DATA` one for the vectors.

| Script | What it does |
|---|---|
| `early.py BIN N` | Builds an index on `N` tables of two remote files each, which must not hang: the scan that finds the length of a vector ends early for all workers. Needs `S3SIM` as [../nested](../nested/README.md) does, and no data |
| `mix.py BIN LAKE SEED N` | Makes a table from `SEED`, of files written in many ways (pages that cut rows, both page versions, dictionaries, split bytes, with and without indexes, deletes), with nulls and vectors of other lengths, and compares `N` random queries. Needs no data. The table stays if something differs |
| `mk.py DATA LAKE [ROWS]` | Makes the tables `small` (random, 3,000 rows) and `emb` (100,000 real vectors, or `ROWS`) |
| `mk_s3.py DATA ROOT [ROWS]` | Makes `emb` as `s3://lake/emb` below `ROOT`, to be served by `s3sim ROOT` |
| `cmp.py BIN LAKE SEED N` | Compares `N` random queries over `small` |
| `large.py BIN LAKE DATA` | Compares and times top-k and filter queries over `emb`; make it with 200,000 rows |
| `approx.py BIN LAKE SEED N` | Fills, indexes, adds to, deletes from and reindexes a random table, and compares `N` searches through its indexes with exact ones. Needs no data |
| `recall.py BIN LAKE TABLE DATA/q.npy [N] [K] [LISTS...]` | How many of the true nearest rows an index finds, and how fast. The table has `id` and `emb`, and an index for cosine. With a filter in the environment variable `WHERE`, compared with the exact search. Use `WHERE=true` for a table with deleted rows |
| `compact.py BIN SEED N` | Compacts `N` random tables with vector indexes, in order or sorted, whole or in part, with files that no index covers and deleted rows, and compares searches of every cluster with exact ones. Prints how many parts were made by renumbering rows. Needs no data |
| `measure_reach.py TRAIN TEST cosine\|l2 [ROWS]` | A fixed number of lists against one chosen per query by the distances of the centroids, on two Parquet files with a column `emb` |
| `remote.py S3SIM DATA/q.npy N K LISTS BIN@ROOT...` | Recall, requests, bytes and latency over the simulated S3, for several builds or several copies of the lake of `mk_s3.py`. Each query is its own process |
| `shifted.py BIN... [DATA.npy]` | Recall where all vectors are moved off the origin by 1 and 10 per dimension, which changes no distance. Needs no data |
| `region.py LAKE TABLE N` | Prints a filter for `WHERE` that keeps the `N` rows most like one row, far from most queries |
| `prepare.py DATA` | Turns the download below into arrays |
| `mk_set.py DATA LAKE` | Makes `emb` and `q.npy` from another of VectorDBBench's sets, such as `openai_medium_500k` |
| `unlike.py DATA` | Makes queries unlike the data for `recall.py` |
| `measure_lists.py`, `measure_codes.py`, `measure_centroids.py`, each with `DATA`, in this order | The measurements of the design. They need 16 GB of memory and some minutes each |
| `measure_probes.py DATA [ROWS...]` | How many lists reach the true neighbours at 50,000, 200,000 and 1,000,000 rows. Leaves `ivf.npz` for the next two. The largest size takes about 3 minutes and 6 GB |
| `measure_layout.py DATA [QUERIES] [PROCESSES]` | Requests and bytes by the order of lists and raw vectors, and recall by the width of codes, for [the second review](../../docs/research/search-second-review.md) |
| `measure_bound.py DATA [QUERIES] [PROCESSES]` | Candidates ranked exactly: a fixed number against RaBitQ's error bound |

The vectors are VectorDBBench's Cohere set: 1,000,000 of 768 floats, 1,000 queries, and the true neighbours of each. Put
`train.parquet`, `test.parquet` and `neighbors.parquet` from
`https://s3.us-west-2.amazonaws.com/assets.zilliz.com/benchmark/cohere_medium_1m/` in `DATA`, 3.1 GB in all, and run
`prepare.py`.

Ten million vectors of 128 floats come from the SIFT set beside it, `sift_large_50m/` (`train-00-of-50.parquet` to `train-09-of-50.parquet` and
`test.parquet`): `CREATE TABLE emb AS SELECT id, emb::FLOAT[] AS emb FROM read_parquet(..)`, `CREATE INDEX ON emb USING ivf (emb)`, then
`remote.py` with `METRIC=l2` and the test vectors as `q.npy`. The table takes 1.3 GB, the index 5.7, and temporary files as much again.
