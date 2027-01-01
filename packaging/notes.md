| System | Download |
|---|---|
| macOS 15 or newer, Apple Silicon | `macos-arm64.tar.gz` |
| Debian 12, Ubuntu 22.04 or newer | `.deb`: `sudo apt install ./iceblood_*.deb` |
| Fedora, RHEL 9 or newer | `.rpm`: `sudo dnf install ./iceblood-*.rpm` |
| Other Linux with glibc 2.34 or newer | `linux-x86_64.tar.gz`, `linux-arm64.tar.gz` |
| Windows, x86-64 | `windows-x86_64.zip` |
| [Notebook](https://github.com/nicosuave/iceblood/blob/main/docs/notebook.md), macOS 15 or newer, Apple Silicon | `notebook-…-macos-arm64.zip` |
| Notebook, Windows, x86-64 | `notebook-…-windows-x86_64.zip` |

The archives and Linux packages include the [ADBC driver](https://github.com/nicosuave/iceblood/blob/main/docs/server.md#adbc-driver) for Python, Go, Rust, R and C/C++: `libadbc_driver_iceblood.so`, `.dylib` on macOS, `adbc_driver_iceblood.dll` on Windows.

x86-64 processors need AVX2. Every file has its SHA-256 in a file of the same name with `.sha256` after it.

The macOS command isn't notarized by Apple, unlike the notebook's app, so macOS refuses to open it when a browser downloaded it.

[Getting started](https://github.com/nicosuave/iceblood/blob/main/docs/getting-started.md) · [Documentation](https://iceblood.org)

A release of fixes and speedups on top of [0.5.0](https://github.com/nicosuave/iceblood/releases/tag/v0.5.0).

## Faster

- **Recursive queries** keep the hash index of a table that doesn't change between turns, for left, semi and anti joins too, run shared `WITH` queries once before the first turn, put small tables first in the join order, and free each turn's lists, structs and maps when it ends. Three slow puzzle queries take 0.38, 0.40 and 0.08 s instead of 4.95, 1.23 and 2.62 (8 workers). One with lists in its rows takes 4.7 s instead of 60. A sudoku search with 84 million rows takes 59 s instead of 360 (4 cores).
- **`WITH` queries that read the outer row** are computed once for all their readers, where chains of them grew exponentially.
- **Joins and unions that spill** go straight into the files of `COPY`, `CREATE TABLE AS` and `INSERT`. Two left joins to one grouping under `--memory 1000` write 1.5 GB to disk instead of 3.0 and take 8.7 s instead of 12 (4 workers). Rows with a null key aren't written to disk at all.
- **Joins on text keys** number small and middle-sized build sides on all cores: TPC-DS Q4, Q11 and Q74 at scale factor 10 take 11 to 14% less time (4 cores).

## Changed

- **`--memory`** holds with many threads: from 9 workers on a statement aims below the limit, by up to a sixth of it from 32 on. Statements that spill on that many threads take about 10% longer, others don't.

## Fixed

- **`UPDATE` with `random()`, `gen_random_uuid()`, `uuidv7()` or `nextval()`** wrote the same value to several rows of a large table, in 0.5.0 too. Rows that were written that way stay as they are: compare `count(*)` with `count(distinct id)` and run the `UPDATE` again where they differ.
- **`INSERT` and `CREATE TABLE AS` into a table with more than 32 partitions** no longer crash when the query groups by a text column with many different values. The statement failed before its commit, in 0.5.0 too.
- **The ADBC driver** exports only `AdbcDriverInit` and `AdbcDriverIcebloodInit` on Linux and macOS, as the ADBC Driver Foundry requires. 51 internal functions were visible too, and still are on Windows.
- **`COPY .. TO STDOUT`** over the PostgreSQL protocol sends each row as a message of its own, as PostgreSQL does. psycopg's `copy.rows()` lost rows without an error.
- **Parameters cast to integer types** over the PostgreSQL protocol, such as `$1::UINT8` or `$1::INT32`, are described with that type. Unsigned ones had a type of another width, others were described as text.
- **The shared page cache** could keep the memory of a page that was removed while a query mapped it until the next removal.
- `THIRD_PARTY_NOTICES.md` names the sources of Blood's standard library.
