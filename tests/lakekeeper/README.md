# A real Lakekeeper

Reads tables of a [Lakekeeper](https://github.com/lakekeeper/lakekeeper) catalog with iceblood and DuckDB, and compares. It takes a build
of Lakekeeper, Postgres, and moto as the store, so it is run by hand.

1. Build Lakekeeper: `SQLX_OFFLINE=true cargo build -p lakekeeper-bin` (about 50 minutes on 4 cores). Commit 015778e was used.
2. Postgres 16 on port 5544, and the store: `pip install -r ../requirements.txt`, `moto_server -p 9200`.
3. `. ./env.sh; lakekeeper migrate; LAKEKEEPER__SKIP_STORAGE_VALIDATION=true lakekeeper serve`. The storage check has to be off because moto
   doesn't enforce the narrowed policies that Lakekeeper tests for. Then `POST /management/v1/bootstrap` with `{"accept-terms-of-use": true}`.
4. `python mkwh.py` makes a warehouse with temporary keys, `strict`, and one that only signs, `sign`. `python load.py strict` and
   `python load.py sign` fill them; the second needs `pip install s3fs`. `python duck.py more` adds tables with delete files to `strict`.
5. Turn on moto's signature checks: `POST /moto-api/reset-auth` with body `0` and content type text/plain.
6. `python cmp.py strict BIN` and `python cmp.py sign BIN` compare 32 queries each, and end with an error when one differs.

`oidc.py` is a small identity provider for a second Lakekeeper with `LAKEKEEPER__OPENID_PROVIDER_URI=http://127.0.0.1:8199`. It needs
`pip install pyjwt`. Pass iceblood its settings as `ICEBERG_CATALOG_...=..`, and DuckDB a token as `TOK=..`, after the arguments of `cmp.py`.

All of it passed on 2026-12-23. The scripts have since been tidied for the repository (four loaders became `load.py`, and TPC-H is made by
DuckDB), and in this form steps 4 to 6 have not been run again.
