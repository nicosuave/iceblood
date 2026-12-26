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

**Upgrade if you join by `<`, `<=`, `>` or `>=`.** Queries that combine such a join or `EXISTS` with another join could silently lose rows:

- Versions 0.1.0 to 0.1.4, when a join by one of these is followed by another one, or by an `EXISTS` with such a condition, and makes more than 65,536 pairs from a batch of rows. A chain of `LEFT JOIN`s over two tables of 1,000 rows is enough.
- Versions 0.1.2 to 0.1.4, when an `EXISTS`, `NOT EXISTS` or `IN` with such a condition comes before a join that makes more than 1,048,576 pairs from a batch, with more than one worker.

0.1.5 is 0.1.4 with fixes for these and for more wrong results:

- An `INSERT` that commits after another writer has replaced the table is a conflict now. Its rows could read as `NULL`s. With `--folder`, a commit no longer goes on top of a table that another session dropped or made again, which left it unreadable.
- Plain Parquet files with several columns of one name, or with a column `a.b` beside a struct `a` that has a field `b`.
- Iceberg tables whose files have no field ids, with a name mapping and dots in the names of a struct's fields.
- `FLOAT` values looked up among integers or `DECIMAL` values in a list or a map, map keys beyond 2^53 looked up by a `DOUBLE`, and `-0.0` in constant lists.
- Quantiles in descending order whose share is written as `-0.0`.

Known wrong results that remain, all in 0.1.4 too and to be fixed in the next version:

- `ROLLUP`, `CUBE` and `GROUPING SETS` over a key that is a constant, when a constant is also selected or filtered on.
- `ORDER BY` of an expression with a name that several selected columns have, such as `ORDER BY -b`.
- `GROUP BY ALL` with a key that is always the same, such as `b = NULL`, gives a row for no input.
- `* EXCLUDE (a.i)` after a join with `USING (i)` leaves out `i` of both tables.
- A recursive `UNION` keeps equal intervals that are written differently, such as 1 month and 30 days.
- `'[1, null]'::JSON[]` makes the `null` a SQL `NULL`.

**Coming from 0.1.2 or older**, see the [notes of 0.1.3](https://github.com/nicosuave/iceblood/releases/tag/v0.1.3) too, which fix `ROLLUP`, `CUBE` and `GROUPING SETS` over a join.
