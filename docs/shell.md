# Interactive shell

`iceblood` without a statement opens an interactive SQL shell, modeled on the DuckDB CLI. It runs `~/.iceblood/init.sql` first and takes the same options as one-shot queries (`--folder`, `--memory`, `--workers`, and so on).

```text
$ iceblood
iceblood 0.1.0 (15bc42b0)
Enter ".help" for the commands. Statements end with a semicolon.
prod.shop> SELECT region, count(*) AS orders, sum(total) AS total
      ...> FROM orders GROUP BY region ORDER BY region;
┌─────────┬────────┬───────────────┐
│ region  │ orders │     total     │
│ varchar │ int64  │ decimal(38,2) │
├─────────┼────────┼───────────────┤
│ eu      │      1 │         99.00 │
│ us      │      1 │         12.50 │
└─────────┴────────┴───────────────┘
Run Time: 0.057 s
```

- **Prompt**: The current catalog and namespace, as set by `USE`. A `*` marks an open transaction.
- **Remote servers**: Attach a running [`iceblood serve`](server.md) with `ATTACH 'https://host:8123' AS prod (TYPE iceblood, TOKEN getenv('TOKEN'))` (or in `~/.iceblood/init.sql`) to run queries, writes, transactions, `DESCRIBE`, `SHOW TABLES`, and tab completion against it. See [Attached iceblood servers](storage.md#attached-iceblood-servers).
- **Session state**: `SET` options, variables, macros, prepared statements, temporary tables, attached catalogs, secrets, and open transactions last until the shell exits. The metadata and block caches stay warm between statements.
- **Cancellation**: Ctrl-C cancels the running statement and keeps the session. Reads from the catalog or the store are abandoned at once. A `COPY` stops between two batches of row groups and removes the files it made. Sorts and the final merge of an aggregation finish first, and so do uploads and commits that have been sent: a statement that has committed reports its result, and the statements after it don't run. A third Ctrl-C terminates the process.
- **Progress**: Statements that run longer than 2 s show the share of row groups scanned and the elapsed time. Row groups of files whose footer is not read yet are estimated, and a statement with several scans can fall back when the next one starts. `SET progress_bar_time = MS` changes the delay, `SET enable_progress_bar = false` disables it. Output that is not a terminal never has it.
- **Exit**: `exit`, `quit`, `.quit`, or Ctrl-D on an empty line. An open transaction is rolled back.

## Line editing

Enter submits the text once its last statement ends with a semicolon, and otherwise starts a new line. Pasted text is inserted as is and never runs by itself in terminals with bracketed paste.

| Key | Action |
|---|---|
| Up / Down, Ctrl-P / Ctrl-N | Move between lines, then through the history |
| Page Up / Page Down | Oldest history entry / current text |
| Tab | [Complete](#completion) the word before the cursor |
| Ctrl-R | Search the history backwards. Ctrl-R again finds the next match, Ctrl-G aborts |
| Ctrl-A / Ctrl-E, Home / End | Start / end of line |
| Alt-B / Alt-F, Ctrl-Left / Ctrl-Right | Previous / next word |
| Ctrl-W, Alt-Backspace, Alt-D | Delete to the previous blank / previous word / next word |
| Ctrl-U / Ctrl-K | Delete to the start / end of the line |
| Ctrl-Y | Insert the text deleted last |
| Ctrl-_ | Undo |
| Ctrl-O | Insert a newline |
| Ctrl-L | Clear the screen |
| Ctrl-C | Discard the text |

Keywords, strings and comments are highlighted. `NO_COLOR` or `TERM=dumb` disables colors.

## Completion

Tab inserts what all candidates share, and lists them once there is nothing left to insert.

| Position | Candidates |
|---|---|
| After `FROM`, `JOIN`, `INTO`, `UPDATE`, `DESCRIBE` | Tables, views, CTEs, namespaces, catalogs, table functions |
| After `alias.` | Columns of that table, CTE, or subquery |
| Expressions | Columns of the tables, CTEs, and subqueries in scope, also when `FROM` comes later; table aliases, functions, keywords |
| Strings after `FROM` or `COPY ... TO`, and in `read_csv('...')` and similar | Local files |
| Dot commands | Commands, modes, tables, files |

Names that need quotes are quoted. Table and column names are read from the catalog at the first Tab and cached for a minute, or until a statement other than a query runs.

## Dot commands

A dot command takes one line and no semicolon. Names can be abbreviated while unambiguous.

| Command | Description |
|---|---|
| `.tables [NAMESPACE]` | List the tables and views of a namespace |
| `.schemas`, `.databases` | List namespaces / attached catalogs |
| `.columns TABLE` | Describe a table's columns |
| `.schema [TABLE]` | Print `CREATE TABLE` statements |
| `.mode [MODE]` | Set or print the [output format](#output-formats) |
| `.maxrows N`, `.maxwidth N` | Limits of `duckbox` mode. Default `40` rows and the terminal's width; `.maxrows 0` prints all rows |
| `.headers on\|off`, `.nullvalue TEXT`, `.separator TEXT` | Column names, rendering of `NULL`, and separator of `list` mode |
| `.output [FILE]`, `.once FILE` | Write all following results / the next result to a file. `.output` alone restores standard output |
| `.read FILE` | Run a file of statements and dot commands |
| `.timer on\|off`, `.stats on\|off` | Print the run time (default on) / operator steps and scan statistics |
| `.echo on\|off`, `.bail on\|off` | Print statements before running them / stop scripts at the first error (default on) |
| `.print TEXT`, `.show`, `.help [COMMAND]`, `.quit` | |

## Output formats

`.mode NAME` in the shell, `--mode NAME` for one-shot queries.

| Mode | Description |
|---|---|
| `duckbox` | Box with column types, truncated to the terminal's width and `.maxrows` rows. Default in the shell |
| `box`, `table`, `column`, `markdown` | Aligned columns with all rows in full width |
| `csv` | Comma-separated values. Default outside the shell |
| `tabs`, `list` | Tab-separated values / values joined by `.separator` |
| `line` | One `column = value` per line |
| `json`, `jsonlines` | JSON array / newline-delimited objects. Nested values are strings; `NaN` and infinities are strings |
| `html` | HTML table rows |
| `trash` | Discards rows, for timing |

## Scripts

When standard input is not a terminal, statements and dot commands are read from it and results are written as CSV. The exit code is 1 after an error.

```sh
echo "SELECT 42 AS answer;" | iceblood
iceblood --mode json < report.sql > report.json
```

## History

Entries are appended to `~/.iceblood/history` (mode `0600`). `ICEBLOOD_HISTORY` names another file; an empty value disables it.

> [!NOTE]
> Entries that may contain a credential are never written to the file: everything with `secret`, `token`, `password`, `credential`, `signature`, or `attach` in it, whether or not it parses. They stay available with the Up key until the shell exits.
