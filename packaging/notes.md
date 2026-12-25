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

**Upgrade if you chain joins by `<`, `<=`, `>` or `>=`.** Every earlier version could return too few or wrong rows, without an error, when such a join is followed by another one or by an `EXISTS` with such a condition, and the first makes more than 65,536 pairs from a batch of rows. A chain of `LEFT JOIN`s over two tables of 1,000 rows is enough.

0.1.5 is 0.1.4 with this and two more fixes for wrong results:

- Plain Parquet files with several columns of one name, or with a column `a.b` beside a struct `a` that has a field `b`. Iceberg tables weren't affected.
- `FLOAT` values looked up among integers or `DECIMAL` values in a list or a map, map keys beyond 2^53 looked up by a `DOUBLE`, and `-0.0` in constant lists.

A known wrong result remains, to be fixed in the next version: `ROLLUP`, `CUBE` and `GROUPING SETS` over a key that is a constant, when the same constant is also selected or filtered on.

**Coming from 0.1.2 or older**, see the [notes of 0.1.3](https://github.com/nicosuave/iceblood/releases/tag/v0.1.3) too, which fix `ROLLUP`, `CUBE` and `GROUPING SETS` over a join.
