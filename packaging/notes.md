| System | Download |
|---|---|
| macOS 15 or newer, Apple Silicon | `macos-arm64.tar.gz` |
| Debian 12, Ubuntu 22.04 or newer | `.deb`: `sudo apt install ./iceblood_*.deb` |
| Fedora, RHEL 9 or newer | `.rpm`: `sudo dnf install ./iceblood-*.rpm` |
| Other Linux with glibc 2.34 or newer | `linux-x86_64.tar.gz`, `linux-arm64.tar.gz` |
| Windows, x86-64 | `windows-x86_64.zip` |
| [Notebook](https://github.com/nicosuave/iceblood/blob/main/docs/notebook.md), macOS 15 or newer, Apple Silicon | `notebook-…-macos-arm64.zip` |
| Notebook, Windows, x86-64 | `notebook-…-windows-x86_64.zip` |

x86-64 processors need AVX2. Every file has its SHA-256 in a file of the same name with `.sha256` after it.

The macOS command isn't notarized by Apple, unlike the notebook's app, so macOS refuses to open it when a browser downloaded it.

[Getting started](https://github.com/nicosuave/iceblood/blob/main/docs/getting-started.md) · [Documentation](https://iceblood.org)

0.1.4 is 0.1.3 with five fixes, which the dbt adapter needs:

- `CREATE OR REPLACE TABLE` over a table with a sort order works in catalogs that refuse a second unsorted order.
- `CREATE OR REPLACE VIEW` reuses the schemas and versions that the view already has. Apache Polaris refused to go back to an earlier definition.
- `COMMENT ON COLUMN` takes columns of views.
- `DROP SCHEMA .. CASCADE` works after a `CREATE TABLE` in that schema was rolled back, with `--folder`.
- `information_schema` and the `duckdb_` catalog functions no longer fail when another client drops a schema meanwhile.

Known wrong results that remain, to be fixed in the next version:

- Some Parquet files with several columns of one name. Iceberg tables aren't affected.
- `ROLLUP`, `CUBE` and `GROUPING SETS` over a key that is a constant, when the same constant is also selected or filtered on.
- A map with `BIGINT` keys, looked up by a `DOUBLE` beyond 2^53, and `FLOAT` values looked up among `DECIMAL` values in a list.

**Coming from 0.1.2 or older, upgrade if you use `ROLLUP`, `CUBE` or `GROUPING SETS` over a join**: groups could be merged or get the wrong keys, without an error. See the [notes of 0.1.3](https://github.com/nicosuave/iceblood/releases/tag/v0.1.3).
