# Notebook

`iceblood notebook [FILE]` opens a native window with SQL and Markdown cells. A notebook is a plain `.sql` file: it diffs cleanly, and `iceblood --file` runs it unchanged unless its cells read each other or use inputs. The options of the command line (`--folder`, `--memory`, `--no-init`, and so on) apply, and `~/.iceblood/init.sql` runs first.

## Install on macOS

```sh
brew install --cask nicosuave/tap/iceblood-notebook
```

This installs *Iceblood Notebook.app*, which contains the window and the engine and needs nothing else. It requires Apple silicon and macOS 15 or newer, and is signed and notarized by Apple. Without Homebrew, unpack `iceblood-notebook-*-macos-arm64.zip` from the [releases page](https://github.com/nicosuave/iceblood/releases/latest) and move the app to *Applications*.

- **Files**: `.sql` and `.sqlnb` files open with *Open With* in the Finder, or when dropped on the app's icon. The app has one window, so a file replaces the open notebook, which is saved first; of several files the first is opened.
- **Catalogs**: The app attaches them from `~/.iceblood/init.sql`. It does not see environment variables that a shell profile sets, such as `ICEBERG_CATALOG_URI` or `AWS_PROFILE`. Command line options are not available; use `iceblood notebook` for them.
- **Command line**: The app contains the `iceblood` command at `/Applications/Iceblood Notebook.app/Contents/MacOS/iceblood`. A separately installed `iceblood notebook` opens the window of the app in *Applications*.

## Install on Windows

Unpack `iceblood-notebook-*-windows-x86_64.zip` from the [releases page](https://github.com/nicosuave/iceblood/releases/latest) and start `iceblood-notebook.exe`, or run `iceblood notebook FILE` in that folder. It contains the engine and requires an x86-64 CPU with AVX2.

## Build from source

The window is a separate program written with Blood's UI package. Build it next to `iceblood`:

```sh
mkdir -p dist
pkg/version/stamp.sh blood build iceblood.main --release -o dist/iceblood
apps/notebook/build.sh dist/iceblood-notebook --release     # opened by `iceblood notebook`
dist/iceblood notebook report.sql
apps/notebook/mac/app.sh dist                               # dist/Iceblood Notebook.app
```

On macOS, `build.sh` links against the macOS 26 SDK or newer if an installed Xcode has it; the window still runs on macOS 15. With an older SDK, macOS draws the window buttons and corners in their older style.

The window and the engine use Blood 0.0.25 on every platform. On Windows, run the scripts in Git Bash.

The Linux window requires [Blood's desktop dependencies](https://github.com/anomalyco/blood/blob/v0.0.25/README.md), including Clang 19+, Vulkan and wgpu-native v29. We ship the desktop window on macOS and Windows.

## Cells

- **SQL**: One cell per statement. A cell may hold several statements while it is edited; it shows the result of the last one that returns rows, and saving splits them.
- **Markdown**: Headings, lists, quotes, code, links, and emphasis. Double-click to edit.
- **Titles**: Double-click a title, or *Rename* in the cell menu. The first title also names the cell (`Sales by day` becomes `sales_by_day`); double-click the name to change it. References in other cells are not renamed.
- **References**: A named cell can be read like a table: `SELECT * FROM by_region` runs with the statement of `by_region` as a CTE, and with those of the cells that it reads. The name takes precedence over a table; qualify the table (`main.by_region`) to reach it. The cell must be a single query. Nothing is materialized, so the cell read runs again each time.
- **Parallel runs**: Up to four cells run at once. A cell that reads another includes its query, so cells with only queries never wait for each other. Statements that change the session or a table, such as `SET`, `ATTACH`, `CREATE`, and `INSERT`, run one at a time in notebook order, and a query waits for those that it may depend on. `EXPLAIN ANALYZE` runs alone.
- **Session state**: All cells share one session, so temporary tables, variables, `USE`, `ATTACH`, and open transactions carry over in the order the cells are started. In an open transaction and after `SETSEED`, cells run one at a time.
- **Completion**: Keywords, functions, tables, namespaces, and columns appear while typing. Up and Down choose, Tab or Enter inserts, Escape closes, and Ctrl-Space opens the list. Not available while a statement runs.
- **Errors**: Shown under the cell with line and column. Cells that depend on a failed one don't run; the others do.
- **Run cell and downstream**: Runs the cell and the cells that read it, directly or through others. *Run stale cells* in the command palette does so for all cells edited since their last run.
- **Format SQL**: Puts each clause on its own line and breaks lists and conditions that exceed 80 columns. Only whitespace changes; a statement with an open quote or parenthesis is left as it is.
- **Hide code**: Collapses the statement to its first line. Not saved in the file.
- **Cancellation**: *Stop* cancels the running statements and keeps the session.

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
| `-- time: day` | Time column of the result for the date range of the [app view](#app-view), or `none` |
| `-- key: value` | Other cell settings, kept as written but not used yet |
| `/* input ... */` followed by `;` | Input cell, see [Inputs](#inputs) |

## Results

Tables scroll through all rows of a result. The engine keeps results of more than 10,000 rows or 8 MiB until the cell runs again or is deleted, and the window fetches blocks of 512 rows and 32 columns as Arrow record batches when they come on screen, also while another query runs. Kept results that together exceed a quarter of the memory limit move to temporary files. Values are cut at 512 bytes in a table; a double click shows the whole value.

Charts and pivot tables are computed from the first 10,000 rows, up to 8 MiB. The row count above them says so, for example *10k of 2.3M rows*; the exact numbers appear on hover.

- **Sorting**: Click a column header for ascending, descending, and original order; Shift-click adds a column to the sort.
- **Column menu**: Opened by the arrow in a header or a right click. Sorts, filters, freezes, hides, or inspects the column.
- **Frozen columns**: *Freeze column* keeps a column at the left while the others scroll. Tables wider than the window have a scroll bar below the rows, and those with more rows than fit one beside them.
- **Scrolling**: vertical scrolling moves the page until a cell of the table is clicked; the clicked table then scrolls its rows and returns to the page at its first or last row with the next gesture. Horizontal scrolling (or Shift and the wheel) always goes to the table under the pointer. A gesture stays with the target it started on, momentum included.
- **Column filters**: Shown beside *Table*, *Pivot*, and *Chart* together with the sort order, where they can be changed or removed. What doesn't fit there is listed under *+2*. All filters must hold.
- **Columns**: Lists the columns, to show and hide them.
- **Search**: Filters the rows by the text in any visible column, ignoring case.
- **Selection**: Drag over cells, or Shift-click to extend; click a row number for the whole row. Count, sum, average, minimum, and maximum are shown below the table, and Ctrl-C copies the cells without a header.
- **Full values**: Double-click a cell.
- **Keys**: With a cell selected, the arrow keys, Page Up, Page Down, Home, and End move the selection, with Shift they extend it, and Ctrl-Up and Ctrl-Down go to the first and last row. Escape clears the selection.
- **Height**: Drag the bar below a table or chart, up to 1,000 points. Not saved in the file.
- **Copy**: Copies all rows of the table, as filtered and sorted, and its visible columns with a header as tab-separated text, up to 64 MiB. Export larger results.
- **Progress**: A running cell shows its elapsed time and the share of row groups scanned, estimated as in the [shell](shell.md).
- **Export**: *Export chart* in the cell menu writes the chart as SVG, in light colors. *Export result* writes all rows as CSV, TSV, JSON, or Parquet. It runs the last statement again through [`COPY`](parquet.md#writing-parquet-files-copy), without the search and sorting of the table. Replacing a local file asks first; objects in an object store are replaced without asking.
- **Number format**: Chosen per column from its first 1,000 values, and used in tables, chart tooltips and number tiles. Decimals that are zero in every row are omitted. Otherwise all values have the same number of decimals: at most two, more if the median is below 0.1, and always two for a `DECIMAL` with scale 2. A value that would round to zero shows its first two significant digits. Thousands have separators, except in columns whose name ends in a word such as `id`, `key`, `code` or `zip`, and in years. Copies and exports keep the full value.
- **Format menu**: *Format…* in the menu of a numeric column sets it to plain, number, compact, percent (a fraction times 100), or currency. The cell stores it as `-- table { formats: { "fare": "$,.2f" } }`, which takes any format that [`yFormat`](#chart-options) does. A chart of that column uses it unless it sets `yFormat`.

| Column type | Filter operators |
|---|---|
| Text and other | Contains, does not contain, is, is not, is empty, is not empty |
| Numeric | =, ≠, >, ≥, <, ≤, is empty, is not empty |
| Temporal | is, before, on or before, after, on or after, is empty, is not empty |
| Boolean | is true, is false, is empty, is not empty |

Sorting, filters, and search cover all rows; for results that the engine keeps they run there. They are not saved in the file, nor are hidden and frozen columns. Kept results sort text by its bytes, as `ORDER BY` does, and number their rows by position in the sorted table.

### Inspector

The button at the right of the title bar opens a panel with two tabs:

- **Results**: Each column of a result with its type, share of nulls, and distribution, or its most frequent values. Select a column for its statistics: distinct values, minimum, maximum, mean, standard deviation, and quartiles. Computed from the received rows; the panel says so if the result has more. *Compute for all rows* then runs `SUMMARIZE` over the statement: the statistics of a column cover the whole result, with approximate quartiles and distinct counts, while histograms and frequent values stay those of the received rows.
- **Queries**: The last 200 runs with time, duration, and row count or error. Kept while the window is open.

## Pivot tables

*Pivot* above a result groups the received rows by the values of columns:

| Field | Meaning |
|---|---|
| Rows, Columns | Any number of columns each. Up to 200 columns are shown |
| Value | The column that is aggregated; without one, rows are counted |
| Show | `Count`, `Count distinct`, and for numeric values `Sum`, `Average`, `Min`, `Max` |

Totals of rows and columns are aggregated from the underlying values, not from the cells of the pivot table. Sorting and copying work as in the table. The pivot table is kept while the notebook is open, but not saved in the file.

## Inputs

An input cell is a control whose value statements use as `{{name}}`:

```sql
/* input
name: grain
label: Time grain
type: dropdown
options: [day, week, month]
default: month
*/
;

SELECT date_trunc({{grain}}, day) AS bucket, sum(total) AS total FROM orders GROUP BY ALL;
```

| Type | Options | Literal in SQL |
|---|---|---|
| `text` | | `'O''Brien'` |
| `number` | | `12.5` |
| `slider` | `min` (0), `max` (100), `step` (1) | `30` |
| `dropdown` | `options` | `'month'`, or `7` if all options are unquoted numbers |
| `multiselect` | `options`, `default` as a list | `('east', 'west')` |
| `date` | | `DATE '2026-01-31'` |
| `checkbox` | | `TRUE`, `FALSE` |

- **Values** are inserted as literals and never as SQL text. `{{name}}` inside strings and comments is left as written. An empty value is an error, or `NULL` with `optional: true`.
- **Changes** rerun the cells that use the input, directly or through a cell they read, if they have run before. They are not saved; the file holds only `default`.
- **Definition**: *Edit definition* in the cell menu, or double-click the label.

## Charts

*Chart* above a result replaces the table with a chart and saves it as a directive above the statement:

```sql
-- @monthly [Sales by month]
-- line { x: "month", y: "total", color: "region" }
SELECT date_trunc('month', day) AS month, region, sum(total) AS total FROM orders GROUP BY ALL;
```

| Field | Value |
|---|---|
| Type | `bar`, `line`, `area`, `scatter`, or one of the types below |
| `x` | Column of the x axis. `DATE`, `TIMESTAMP`, and numbers have a continuous axis, except under bars, where each distinct value has a place of its own |
| `y` | Numeric column, or a list of them (`["total", "cost"]`) with a series each. Rows with the same `x` and `color` are summed, except in scatter plots |
| `color` | Optional column that splits the values into series. Bars and areas are stacked, histogram bars are grouped |

| Type | Fields |
|---|---|
| `pie`, `donut` | `x` is the category and `y` the value. Sectors are in descending order. Negative values are omitted |
| `histogram` | `x` is a numeric column. The bin width follows the Freedman-Diaconis rule, with at most 100 bins |
| `heatmap` | `x` and `y` are the columns and rows of the grid. `value` is the numeric column that is summed per cell; without it, rows are counted |
| `box` | Distribution of `y` per `x`, which is optional: quartiles (linear interpolation), whiskers to the farthest value within 1.5 interquartile ranges, and outliers |
| `violin`, `ridgeline` | Gaussian kernel density, each scaled to the same width: of `y` per `x` for `violin`, of `x` per `color` for `ridgeline`. The bandwidth follows Silverman's rule |
| `ecdf` | Share of rows with at most the value of `x`, a line per `color` |
| `waterfall` | `y` is the change of each step `x`, in row order. Nothing is summed |
| `range` | Bars from `x` to `xEnd` in the lane `y`. Overlapping intervals of a lane are stacked; equal ends draw a milestone. `label` is written at the bar |
| `bullet` | `y` against the optional `target` for each `x`, over optional background bands that end at the columns of `ranges` |
| `control` | Individuals chart of `y` in the order of `x`: mean and limits at 3 standard deviations, estimated as the mean moving range / 1.128. Points outside are highlighted |
| `calendar-heatmap` | `y` summed per day of `x`, in weeks. Days without rows are zero |
| `correlation` | Pearson correlation of each pair of `fields`, over the rows that have both values |
| `metric` | Tiles with a value as text, eight at most. If `x` is a number or time, one per column of `y`: the value at the last `x` over a line of all values. If `x` is text, one per row. Without `x`, one per column of `y` from the last row. `y` defaults to the first numeric column. `compare` is a column, or a list as long as `y`, and shows the relative change from its value |
| `radial`, `radial-line`, `radial-area` | `y` summed per `x` around a circle. With `clock`, `x` is a timestamp and rows are placed by hour |

- **Defaults**: The first temporal or text column over the first other numeric column, colored by the next text column; a line for temporal `x`, bars otherwise.
- **Limits**: Charts use the received rows only. They show 400 bars, steps, and intervals, 4,000 points, 100 distributions with 2,000 outliers, 50 bullets, 106 weeks, 50 correlated columns, 120 values around a circle, and heatmaps of 200 by 60 cells; longer lines are reduced to the extremes of 300 ranges.
- **Block form**: A chart in a block comment (`line:` with an indented `key: value` per line) is read as well. Changing it in the window rewrites it as a single line.
- **Other fields and types** of a directive are kept as written but not drawn.

### Chart options

*Customize* at the right of a chart sets options in its directive. Options that a new chart type lacks are dropped when the type changes.

| Option | Default | Description |
|---|---|---|
| `sort` | `x-asc` for bars, else `none` | Order of a categorical x axis or of sectors: `none` (row order; descending sectors), `x-asc`, `x-desc`, `value-asc`, `value-desc` |
| `stacked` | `true`; `false` for histograms | Stacks the series of bars, areas, and histograms. Otherwise bars are grouped and areas overlap |
| `maxSeries` | `12` | Number of series or sectors shown, largest first, at most 50 |
| `showOther` | `true` for sectors, histograms, and stacked bars and areas | Sums the remaining series as *Other* instead of omitting them |
| `bins` | Automatic | Number of histogram bins, 1 to 512 |
| `orientation` | `vertical`; `horizontal` for ranges and bullets | Direction of the values in box, violin, range, and bullet charts |
| `showOutliers` | `true` | Outliers of box plots |
| `bandwidth` | Silverman's rule | Standard deviation of the density kernel, in units of the values |
| `center`, `lower`, `upper` | Computed | Columns with the mean and limits of a control chart |
| `weekStart` | `monday` | `monday` or `sunday`, for calendars |
| `clock` | None | `12` or `24`: hours around a radial chart, for the last 12 or 24 hours up to the latest row |
| `normalization` | `count` | Histogram values: `count`, `probability` (share of the series), or `density` (share per unit of x) |
| `cumulative` | `false` | Adds up histogram bins from the left; with `density`, the integral |
| `lower`, `upper`, `interval` | None | See [Intervals](#intervals) |
| `legend` | `auto` | `auto` (above the chart), `bottom`, or `none` |
| `xLabel`, `yLabel` | None | Axis titles |
| `labels` | None; percentages on sectors of at least 5% | Column written at each value: the `y` column, or another one. Labels that would overlap are omitted, as are all labels above 600 values |
| `xFormat` | By the range of the axis | Format of the x axis: [d3-time-format](https://d3js.org/d3-time-format) notation for temporal values, e.g. `%b %Y`, that of `yFormat` for numbers |
| `yFormat` | Shortest | Number format of the y axis, data labels, and tooltips, in [d3-format](https://d3js.org/d3-format) notation, e.g. `$,.0f` or `.1%`. Types `f`, `%`, `d`, `e`, `g`, `r`, `s`, `p`; no fill, alignment, or width |
| `yScale` | `linear` | `log` draws a logarithmic y axis. A chart with zero or negative values stays linear and says so |

### Mixed series

`series` changes how single value columns of a bar, line, or area chart are drawn, or adds columns. All series share the y axis.

```sql
-- bar { x: "month", y: "revenue", series: [{ y: "margin", type: "line", label: "Margin" }] }
```

`type` is `bar`, `line`, `area`, or `scatter`; `label` replaces the column name. Bars stack with bars and areas with areas. *Series type* in *Customize* sets the type once a chart has several value columns.

### Intervals

`lower` and `upper` are columns with the bounds of `y` in the same row, such as confidence limits:

```sql
-- line { x: "day", y: "forecast", lower: "p10", upper: "p90", interval: "band" }
```

| `interval` | Types |
|---|---|
| `band` | `line`, `area` |
| `error-bars` | `line`, `scatter`, `bar` |

Requires a single `y` column and unstacked series. Rows whose bounds are missing or reversed, and values summed over several rows, have no interval.

### Reference lines

`references` draws constant lines across bar, line, area, scatter, waterfall, and control charts. The axes extend to include them.

```sql
-- line { x: "day", y: "latency", references: [{ axis: "y", value: 250, label: "SLO" }] }
```

`axis` is `y` by default. `x` requires a numeric axis. On a logarithmic axis, values of zero or less are omitted. *Reference lines* in *Customize* takes the lines of the y axis as `250 SLO; 100`.

### Chart cells

A cell without a statement can show the result of another cell, so that one result has several charts. *Add chart cell* in the cell menu adds one:

```sql
-- bar { x: "region", y: "total" }
-- dataset: monthly
;
```

Running it runs the cell it is about, and every run of that cell updates it. It can be referenced by other cells like the cell it is about.

## App view

*App* in the title bar shows the notebook without its statements: Markdown across the page, and between it charts and tables two abreast, under a bar of inputs and filters. A result alone between two texts takes the full width. Cells that return no rows are left out. Filters are kept while the notebook is open, not saved in the file, and do not affect the notebook view.

| Control | Applies to | Condition |
|---|---|---|
| Inputs | Cells that use the input | See [Inputs](#inputs) |
| Date | The time column of each result: the `time` directive, else the chart's `x` if it is temporal, else the first temporal column | Both ends inclusive. Presets such as *Last 7 days* end on the current UTC date |
| *Filter*, numeric column | Results with a column of that name | Minimum, maximum, or both |
| *Filter*, other column | Results with a column of that name | Any of the selected values, or *Contains* for a case-insensitive substring |

- **Evaluation**: A filter applies to the result of a cell, not to the tables it reads. The last statement runs again as `SELECT * FROM (...) WHERE ...`, so filters cover all rows and not only the received ones; the statement's `ORDER BY` is preserved. Earlier statements of the cell do not run again. Filters are applied to queries only, not to `DESCRIBE` or `SHOW`.
- **Uncovered results**: A result without a filtered column keeps all of its rows and is labeled *Not filtered by* with the column.
- **Values** offered for selection come from the received rows, at most 100 at a time.
- **Auto-run**: On by default. When off, changes to filters wait for *Apply*.

## Sidebar

- **Files**: Folders and `.sql` and `.sqlnb` files below the notebook's folder. Search covers the names in opened folders.
  - Hidden folders, macOS packages (`.app`, `.framework`, and so on), and folders without a notebook at any depth are left out. Open folders and those created in the window stay listed.
  - Folders are read ahead, 2,000 at most, nearest first. Those beyond, and those directly in the home directory or above it, are read when they are opened and listed without knowing whether they hold a notebook.
  - A window opened from the Finder without a file starts in `~/iceblood`, which is created with the first notebook.
  - **+**: *New notebook*, *New folder*, and *Open*, which takes a path. The menu of a folder creates notebooks and folders in it.
  - Files called just `.sql` are listed, so that they can be renamed.
  - **File menu**: Renames, duplicates, or deletes the file. A path relative to its folder (`../reports/sales`) moves it. The version history moves with it.
  - Folders can be renamed but not deleted.
- **Data**: Attached catalogs, namespaces, tables, views, and columns, read when they are opened. The search covers the names that have been read, including columns. Tables have actions to show their details, insert the name into the cell, and copy it.
- **Narrow windows**: Below 760 points the sidebar and the panel on the right start closed and open over the notebook. A click beside them, *Escape*, or picking a file or table closes them. A window made wide again gets its sidebar back.

### Table details

| Tab | Content |
|---|---|
| Preview | The first 50 rows |
| Columns | Names and types. *Compute statistics* reads the whole table with `SUMMARIZE` |
| Definition | The `CREATE VIEW` statement, or a `CREATE TABLE` statement with the current columns and partition spec. Table properties are not included |

*Query in new cell* adds a cell with a `SELECT` of 100 rows. The menu renames the table or view, or drops it after a confirmation. Tables in a `--folder` in object storage cannot be renamed.

### File import

The plus in *Data* creates a view or table from a file, by path or URL. A view reads the file with every query; a table copies its rows. The file name determines the reader: `.csv`, `.tsv`, and `.txt` use `read_csv`, `.parquet` uses `read_parquet`, `.json`, `.jsonl`, and `.ndjson` use `read_json`, each also with `.gz` or `.zst`. An existing table is never replaced.

## Saving and version history

Edits are saved without being asked for: one second after the last key, every 5 seconds while typing goes on, and when another notebook is opened or the window is closed. Nothing is written without a change.

- **New notebooks** get the file `Untitled.sql`, or the next free `Untitled-2.sql`, in the notebook's folder with the first text. A double click on the title renames the file.
- **Atomic writes**: The text goes to a temporary file in the same folder, which is synced and renamed over the notebook. A crash leaves the old or the new file, never a part. Symbolic links and permissions are kept.
- **Text that can't be saved**, such as an unclosed quote or comment, is reported in the title bar and written once it is complete. Closing the window asks what to do with it.
- **Changes by other programs**, such as an editor or `git checkout`, are detected within 2 seconds and shown; cells with the same text keep their results. If there are unsaved edits too, the file is left alone, both texts go to the history, and the window asks which one to keep.

The clock in the title bar opens the version history: when each version was made and why, the lines that have changed since, and *Restore*, which writes the old text as a new version.

| Property | Value |
|---|---|
| A version is made | After 3 minutes without an edit, after 15 minutes of editing, on Ctrl-S, when the notebook is closed, and before a restore, a deletion, or a change from outside replaces the text |
| Thinning | All versions of the last day, one per hour for the last week, one per day before that |
| Limits per notebook | 90 days, 200 versions, 16 MiB; the newest version always stays |
| Location | `~/.iceblood/history`, laid out like the file system, one `.sql` file per version, readable only by the user |

The history of a deleted notebook is kept. Opening its path again (`iceblood notebook orders.sql`) shows it.

> [!NOTE]
> Versions hold the whole text of a notebook, including credentials written into it. To forget them, delete the notebook's directory in `~/.iceblood/history`.

## Command palette

Ctrl-K lists all actions and shortcuts. With a search text it also finds the notebooks of the folder by name and by content; up to 500 files of at most 1 MiB are searched. Opening a content match goes to it.

*Export as HTML* and *Export as Markdown* write the notebook with up to 100 rows of each result. The HTML file has no scripts, contains charts as SVG, and has a stylesheet for printing. The Markdown file has the rows of a chart's result instead of the chart.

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
| Ctrl-K | Open the command palette |
| Ctrl-F, then Enter / Shift-Enter | Find in SQL and Markdown cells, next / previous match |
| Ctrl-Alt-O | Format the SQL of the cell |
| Ctrl-. | Stop the running statements |
| Ctrl-S | Keep the current state as a version; asks for a path if the notebook has no file |
| Ctrl-= / Ctrl-- / Ctrl-0 | Zoom in / out / reset |

## Settings

The settings apply to all notebooks and are kept in `~/.iceblood/notebook.settings`, one `key = value` per line.

| Key | Default | Description |
|---|---|---|
| `appearance` | `system` | `system` (read when the window opens), `light`, or `dark` |
| `code_size` | `13` | Size of code in points: 11, 12, 13, 14, 16, or 18 |
| `zoom` | `100` | Percent, 80 to 160 |

## AI clients

*Connect an AI client* in the settings and the command palette (Ctrl-K) shows the command that adds iceblood to Claude Code, and the same as JSON for other clients of the Model Context Protocol. It has the `--folder`, `--init`, `--no-init`, and `--namespace` of the window and the folder of its notebooks. The client starts `iceblood mcp` itself, apart from the window: it reads saved files, not temporary tables or what was attached in a cell. Tables are read-only unless you add `--allow-writes`. See [MCP server](mcp.md).

## Process model

The window starts `iceblood notebook --engine` and exchanges JSON lines with it over standard input and output, so no port is opened. If the engine process ends, unsaved text stays in the window and a new engine starts; session state is lost.

## Current limitations

- `size` and `opacity` of charts and horizontal histograms are not implemented.
- Charts are exported as SVG only, not as PNG.
- Right clicks are not reported on X11; use the arrow in the column header.
- Emphasis is shown in a lighter color instead of italics.
- A change of the system's appearance is noticed when the next window opens.
- Blood's `ui` package does not report the phases of trackpad gestures. A pause of 200 ms (500 ms for a notched wheel) ends a gesture.
- On macOS, `ui` draws emoji inside text without color. Table cells and code show them as separate color glyphs; Markdown and labels do not.
- Accessibility elements expose their name as the value, not as the title.
