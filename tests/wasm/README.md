# Checks of the WebAssembly build

They load `apps/web` in headless Chromium, or in WebKit or Firefox with `BROWSER=webkit` or `BROWSER=firefox`, over a local server that stands in for an S3 endpoint with CORS and a REST catalog.
They need Python with `tests/requirements.txt`, and the browsers: `playwright install chromium webkit firefox`, or the path of Chromium in `CHROMIUM`.

```sh
./all.sh                                        # builds the module and runs every check: do this after larger engine changes
python3 make.py h1 ds1                          # TPC-H and TPC-DS SF1 as Iceberg and as Parquet, under $ICEBLOOD_TESTS/wasm
python3 run.py iceblood.wasm h1 --check         # answers against native DuckDB's, and times in one session
python3 run.py iceblood.wasm h1 --cold --latency 30 --runs 1    # a new session for each query, 30 ms a request
BROWSER=webkit python3 run.py iceblood.wasm h1 --check --runs 3    # a worker's stack of 512 KB, as in Safari, with warm caches
python3 features.py iceblood.wasm h1            # catalogs, a page's own files, errors, spilling, with JSPI and without
python3 package.py iceblood-wasm-0.1.1.tgz      # the npm package that wasm/build.mjs packs: plain pages, Vite, webpack, types
```

WebKit gives a worker 512 KB of stack on macOS and, on Linux, as much as the process allows, so `BROWSER=webkit` lowers that limit there.
Queries take the most of it when they are warm: a scan then borrows the pages that the cache has, and borrows nest.

`run.py --engine plain` reads the Parquet files instead of the Iceberg tables, and `--engine duckdb` times DuckDB-Wasm on them.
For that, `DUCKDB_WASM` names the `dist` directory of the npm package `@duckdb/duckdb-wasm`, with `duckdb-browser.mjs` bundled
with its dependencies as `duckdb.js`. DuckDB-Wasm downloads whole files unless `--ranges` is given, which is slower: it reads
ranges one after the other. Its threaded bundle (`--bundle coi`, 1.33.1-dev57.0) can't load the Parquet extension.
