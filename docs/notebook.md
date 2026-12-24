# Notebook

`iceblood notebook [FILE]` opens a native window with SQL and Markdown cells. A notebook is a plain `.sql` file: it diffs cleanly and `iceblood --file` runs it unchanged. The options of the command line (`--folder`, `--memory`, `--no-init`, and so on) apply, and `~/.iceblood/init.sql` runs first.

The window is a separate program written with Blood's UI package. Build it next to `iceblood`:

```sh
blood build iceblood.main --release -o iceblood
apps/notebook/build.sh iceblood-notebook --release     # opened by `iceblood notebook`
./iceblood notebook report.sql
```

> [!WARNING]
> Blood 0.0.19 cannot build the window on Linux and Windows.
> - **Linux**: Fetched packages are compiled with `-fno-gnu-inline-asm`, and the UI package uses inline assembly there.
> - **Windows**: `blood pkg fetch` refuses the UI package. Its hash covers executable bits, which Windows does not have.

## Cells

- **SQL**: One cell per statement. A cell may hold several statements while it is edited; it shows the result of the last one that returns rows, and saving splits them.
- **Markdown**: Headings, lists, quotes, code, links, and emphasis. Double-click to edit.
- **Session state**: All cells share one session, so temporary tables, variables, `USE`, `ATTACH`, and open transactions carry over in the order the cells run.
- **Errors**: Shown under the cell with line and column. *Run all* stops at the first failing cell.
- **Cancellation**: *Stop* cancels the running statement and keeps the session.

## File format

```sql
/* md
# Orders by region
*/
;

-- @by_region [Totals by region]
SELECT region, sum(total) AS total FROM orders GROUP BY region;
```

| Syntax | Meaning |
|---|---|
| `/* md ... */` followed by `;` | Markdown cell |
| `-- @name [Title]` | Cell name and title |
| `-- bar { x: "region", y: "total" }` | Chart of the result, see [Charts](#charts) |
| `-- key: value` | Cell settings, kept as written but not used yet |
| `/* input ... */` | Input cell, kept as written but not shown as a control yet |

## Results

The window receives the first 10,000 rows of a result, up to 8 MiB, with values cut at 64 KiB. The row count above the table is that of the whole result.

- **Sorting**: Click a column header for ascending, descending, and original order. Applies to the received rows.
- **Search**: Filters the received rows, ignoring case.
- **Copy**: Copies the visible rows with a header as tab-separated text.
- **Number format**: Thousands separators; `FLOAT` and `DOUBLE` of 1 or more are rounded to two decimals. Copies keep the full value.

## Charts

*Chart* above a result replaces the table with a chart and saves it as a directive above the statement:

```sql
-- @monthly [Sales by month]
-- line { x: "month", y: "total", color: "region" }
SELECT date_trunc('month', day) AS month, region, sum(total) AS total FROM orders GROUP BY ALL;
```

| Field | Value |
|---|---|
| Type | `bar`, `line`, `area`, or `scatter` |
| `x` | Column of the x axis. `DATE`, `TIMESTAMP`, and numbers have a continuous axis, except under bars, where each distinct value has a place of its own |
| `y` | Numeric column. Rows with the same `x` and `color` are summed, except in scatter plots |
| `color` | Optional column that splits the values into series. Bars and areas are stacked |

- **Defaults**: The first temporal or text column over the first other numeric column, colored by the next text column; a line for temporal `x`, bars otherwise.
- **Limits**: Charts use the received rows only. They show the 12 largest series, 400 bars, and 4,000 points; longer lines are reduced to the extremes of 300 ranges.
- **Other fields and types** of a directive are kept as written but not drawn.

## Sidebar

- **Files**: `.sql` and `.sqlnb` files in the notebook's folder.
- **Data**: Attached catalogs, namespaces, tables, views, and columns, read when they are opened. Tables have actions to preview 100 rows, insert the name into the cell, and copy it.

## Keyboard shortcuts

`Ctrl` is `Cmd` on macOS.

| Key | Action |
|---|---|
| Ctrl-Enter / Shift-Enter | Run the cell / run it and go to the next |
| Ctrl-Shift-Enter / Ctrl-Alt-Enter | Run the selection / the statement at the cursor |
| Enter / Escape | Edit the cell / leave the text |
| Up / Down, K / J | Previous / next cell |
| A / B, with Shift for Markdown | Add a cell above / below |
| Ctrl-Up / Ctrl-Down | Move the cell |
| Delete, Ctrl-Z | Delete the cell / restore it |
| Ctrl-/ | Toggle comments on the selected lines |
| Ctrl-S | Save |
| Ctrl-= / Ctrl-- / Ctrl-0 | Zoom in / out / reset |

## Process model

The window starts `iceblood notebook --engine` and exchanges JSON lines with it over standard input and output, so no port is opened. If the engine process ends, unsaved text stays in the window and a new engine starts; session state is lost.

## Current limitations

- Other chart types, chart options (labels, sorting, scales), pivot tables, input cells, references to other cells, completion, and export are not implemented.
- Emphasis is shown in a lighter color instead of italics.
- Light or dark mode follows the system when the window opens, and can be switched in the sidebar.
