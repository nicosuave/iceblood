# SQL catalogs in PostgreSQL

Each script starts a PostgreSQL server of its own (`pg.py`), with SCRAM logins and TLS, in a temporary directory. They need its programs
(`apt install postgresql`, or `PG_BIN`), `openssl`, and `pip install "pyiceberg[sql-postgres]" pyarrow`.

| Script | What it checks |
|---|---|
| `sharing.py BIN` | iceblood and PyIceberg read and change each other's tables, with both versions of the catalog's tables and several catalogs in them. Six writers of both kinds at once: no row lost or doubled. Transactions over two tables are never seen half made |
| `failures.py BIN [PART..]` | A proxy that cuts the connection before or after the server got a commit, for each kind of change: what the statement says is true. Logins, TLS, secrets, libpq's variables, `READ_ONLY`, a user with only `SELECT`, locked rows, a server that starts again. `ATTACH` contacts nobody, and no output has a password |
| `names.py BIN` | `DROP`, `RENAME` and `CREATE SCHEMA` whose connection breaks at the change, while another client creates, drops or renames something of the same name: what the statement says is true, and the other client's table stays |
| `places.py BIN` | Each new table gets a directory of its own, also when sessions create, rename and drop the same name at once. `remove_orphan_files` refuses a directory that another table of the database is in, and no other |
| `spark.py BIN` | Spark's `JdbcCatalog` and iceblood in turn and at once. Needs what [../spark](../spark/README.md) needs |
| `LAB_CATALOG=postgres ../spark/turns.py BIN SEED STEPS` | Random changes and maintenance by Spark and iceblood in turn, against DuckDB |
