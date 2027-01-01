# Checks for plain Parquet files

They run the same queries in iceblood and in DuckDB 2.0.1 and compare the answers. Both make their own files in a
temporary directory (`data.py`). They need Python with `duckdb==2.0.1` and `pyarrow`.

```sh
python3 compare.py path/to/iceblood                  # local files
python3 large_pages.py path/to/iceblood              # pages and dictionaries of 80 MB, 20 million values in a page
python3 remote.py path/to/iceblood path/to/s3sim path/to/httpfs.duckdb_extension
python3 changed_files.py path/to/iceblood path/to/s3sim [SEED [ROUNDS]]   # files added, replaced and deleted between and during queries
python3 open_files.py path/to/iceblood [SEED [ROUNDS]]   # short queries of many local files that stay open and change between them
python3 file_bounds.py path/to/iceblood [SEED [QUERIES]] # >64 local files with all types, filters, top-N, and in-place rewrites in a session and a server, against DuckDB
python3 footers.py path/to/iceblood [SEED [ROUNDS]]     # first queries of 5 or 90 local files with short, long and damaged footers, each in a new process
python3 mixed_sources.py path/to/iceblood [SEED [ROUNDS]] # random lists of local and HTTP Parquet files with few and many row groups across 1, 4, 8 and 16 workers
python3 replaced_files.py path/to/iceblood SEED N  # filters, MIN/MAX, top-N and joins of one server over 3 to 80 files that are overwritten, renamed over, given their old times or removed between queries
python3 symlinks.py path/to/iceblood SEED ROUNDS  # tables over symlink manifests, requests saved by partition conditions, limits and access rules
python3 symlink_mix.py path/to/iceblood SEED N  # such tables read several times in one statement with other partition conditions, as the source of UPDATE, DELETE, MERGE and views, and in prepared statements
python3 pieces.py path/to/iceblood SEED N [CLIENTS]  # row groups that go to 2 to 32 workers in pieces, through a page cache of 0 to 200 MB, 4 queries at once, over files with odd row groups and pages
python3 drifted.py path/to/iceblood [--seed N] [--sets N]   # files whose columns differ in type, order, case and nesting, against DuckDB
python3 null_columns.py path/to/iceblood [SEED [N [path/to/s3sim]]]  # files in which some columns, or fields of structs, have the type of nulls, against DuckDB; where the first file has only nulls, against what DuckDB answers with union_by_name
python3 write.py path/to/iceblood [path/to/s3sim]    # COPY .. TO
python3 write_running.py path/to/iceblood            # COPY of 2 million rows, which are written while the query runs
python3 write_parts.py path/to/iceblood SEED N       # random COPYs with PARTITION_BY, against DuckDB's directories and files
python3 write_wide.py [--spread] path/to/iceblood .. # seconds, memory and row groups of a COPY of rows of 6 KB, against DuckDB
python3 write_window.py [--memory MB] path/to/iceblood .. # seconds and memory of a COPY of 2M rows of 600 bytes with a window function, against DuckDB
python3 file_size.py path/to/iceblood                # sizes of files written from joins and window functions
python3 write_nested.py path/to/iceblood SEED N     # COPY and CREATE TABLE AS of random lists, structs and maps
python3 write_reals.py path/to/iceblood ..           # seconds to write reals, for several builds and DuckDB
python3 write_nans.py path/to/iceblood [seed [files]] # filters on reals with NaNs, NULLs and signed zeros in files that iceblood wrote
python3 write_lists.py path/to/iceblood ..           # the same for lists, maps and structs of strings
python3 copies.py path/to/iceblood SEED N [MORE ..]  # COPY of N random joins and unions, against DuckDB and the rows on the console
python3 copy_stopped.py path/to/iceblood             # COPY that a signal, Ctrl-C in the shell or a full disk ends halfway
python3 closed_pipe.py path/to/iceblood              # queries whose reader closes the pipe early
```

`write.py` reads what iceblood wrote with DuckDB and pyarrow, and compares the names of files, and which statements are
refused, with DuckDB's own `COPY`.

`copies.py` writes left joins, joins that multiply rows, `UNION ALL` with NULL columns, windows and repeated text keys and
aggregates with 2, 16 and 64 workers and with too little memory. Give it a build of `tests/sql-compare/tiny.sh` as well.

`copy_stopped.py` finds no file under the final name but the one that was there, and no temporary one. As root it mounts a
disk of 20 MB; others name a small one as second argument, or it leaves those checks out.

`remote.py` runs them over `apps/s3sim`, our simulated S3, and shows how many requests and bytes each engine needed.
A few queries are known to differ there; it says why. A last argument picks the queries that contain it.
