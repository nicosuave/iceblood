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

**Upgrade if you use `ROLLUP`, `CUBE` or `GROUPING SETS` over a join.** With two or more keys from the joined table, groups could be merged or get the wrong keys, without an error. All earlier versions do this.

0.1.3 is 0.1.2 with fixes only. These also gave wrong results:

- Looking up a fraction among integers in a list or map: `list_contains([0, 1], 0.4)` was true. The same goes for a `DOUBLE` among `FLOAT` values.
- Casts of JSON arrays to lists of small integer types, and of `TIMESTAMPTZ` and large `UBIGINT` values inside a `VARIANT`.
- `TIMESTAMPTZ` minus an interval of months and hours at the end of a month.
- Lists that mix `HUGEINT` with a smaller constant in `coalesce` or `CASE`.
- Many Parquet files with several columns of one name, and dates and times in files written by Parquet.Net.
- Negative zero and NaN inside lists, structs and maps of files.

Writes report their outcome correctly when an answer is lost:

- A commit that a proxy delivered twice could be reported as a conflict although it had been made, so a client that repeated it wrote the rows twice.
- With `--folder`, a table whose `version-hint.text` was left behind by a writer that died is read at its newest version.
- `CREATE`, `DROP` and `RENAME` say so when the catalog's answer doesn't tell whether the change was made. A server whose engine process is lost during a write answers with SQLSTATE `08007`, outcome unknown.

On a server with `--allow-writes`, abandoned transactions no longer keep others from starting.

Known wrong results that remain, to be fixed in the next version:

- Some Parquet files with several columns of one name. Iceberg tables aren't affected.
- `ROLLUP`, `CUBE` and `GROUPING SETS` over a key that is a constant, when the same constant is also selected or filtered on.
- A map with `BIGINT` keys, looked up by a `DOUBLE` beyond 2^53.

Coming from 0.1.1: `COPY`, `CREATE TABLE AS` and `INSERT` could also write rows twice and lose others there, when they stored the result of a window that didn't fit in memory.
