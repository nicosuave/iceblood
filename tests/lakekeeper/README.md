# A real Lakekeeper

Runs iceblood against a [Lakekeeper](https://github.com/lakekeeper/lakekeeper) catalog: reads are compared with DuckDB, changes with
DuckDB and PyIceberg. It takes a build of Lakekeeper, Postgres, and moto as the store, so it is run by hand.

1. Build Lakekeeper: `SQLX_OFFLINE=true CARGO_PROFILE_DEV_DEBUG=0 cargo build -p lakekeeper-bin` (13 minutes). Commit c51c4a4 was used.
2. Install Postgres 16, and `pip install -r ../requirements.txt s3fs pyjwt`.
3. `./up.sh path/to/lakekeeper` starts and fills everything, and stays until you interrupt it. It uses ports 5544, 8181, 8199, 8281 and 9200.
4. When it says "ready", run `./all.sh path/to/iceblood` in another shell. It takes 4 minutes and ends with an error if a check fails.

There are two warehouses: `strict` hands out temporary keys, `sign` only signs requests. Moto checks every signature. `all.sh` runs:

- `cmp.py WAREHOUSE ICEBLOOD`: 32 queries, over partitions, deleted rows, delete files and a namespace of two levels.
- `changes.py WAREHOUSE ICEBLOOD`: views, tags and branches, the maintenance procedures, `CREATE TABLE AS`, renaming and dropping.
- both again through the second Lakekeeper, which wants OAuth tokens from `oidc.py`, a small identity provider.
- `dml_random.py`, `ddl_random.py` and `writers_race.py` of [../writes](../writes/README.md), with `--catalog`.

To pass iceblood other settings, add them as `ICEBERG_CATALOG_...=..` after the arguments of `cmp.py` or `changes.py`, and a token for DuckDB
and PyIceberg as `TOK=..`. Lakekeeper's own check of the storage is off, because moto doesn't enforce the narrowed policies it tests for.

On 2026-12-23 all of it passed with main at 15ca2ba and #182. Without #182 one check fails: `remove_orphan_files` in `sign`, where the
listing was sent without a signature.
