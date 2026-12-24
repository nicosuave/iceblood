# Checks for plain Parquet files

They run the same queries in iceblood and in DuckDB 2.0.1 and compare the answers. Both make their own files in a
temporary directory (`data.py`). They need Python with `duckdb==2.0.1` and `pyarrow`.

```sh
python3 compare.py path/to/iceblood                  # local files
python3 large_pages.py path/to/iceblood              # pages and dictionaries of 80 MB, 20 million values in a page
python3 remote.py path/to/iceblood path/to/s3sim path/to/httpfs.duckdb_extension
python3 write.py path/to/iceblood [path/to/s3sim]    # COPY .. TO
python3 write_running.py path/to/iceblood            # COPY of 2 million rows, which are written while the query runs
python3 write_wide.py path/to/iceblood ..            # seconds, memory and row groups of a COPY of rows of 6 KB, against DuckDB
python3 file_size.py path/to/iceblood                # sizes of files written from joins and window functions
python3 write_nested.py path/to/iceblood SEED N     # COPY and CREATE TABLE AS of random lists, structs and maps
python3 write_reals.py path/to/iceblood ..           # seconds to write reals, for several builds and DuckDB
python3 write_lists.py path/to/iceblood ..           # the same for lists, maps and structs of strings
```

`write.py` reads what iceblood wrote with DuckDB and pyarrow, and compares the names of files, and which statements are
refused, with DuckDB's own `COPY`.

`remote.py` runs them over `apps/s3sim`, our simulated S3, and shows how many requests and bytes each engine needed.
A few queries are known to differ there; it says why. A last argument picks the queries that contain it.
