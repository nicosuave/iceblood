# Scrolling large results

How data grids show millions of rows, and what follows for the notebook's result tables. Sources were read on 2026-12-25: Glide Data Grid 6.0.3, HighTable 0.26.4 and regular-table 0.10.0 as published on npm, HighTable's article on its scrolling, and AG Grid's documentation.

## How the grids work

| | Glide Data Grid | HighTable | regular-table (Perspective) | AG Grid |
| :-- | :-- | :-- | :-- | :-- |
| Drawing | One canvas | `<table>` with the visible slice | `<table>` with the visible slice | DOM elements of the visible slice |
| Rows that exist at a time | Visible | Visible + 20 of padding | Visible | Visible + buffer |
| Columns that exist at a time | Visible | All | Visible + a pad | Visible |
| Data access | `getCellContent(column, row)`, synchronous, may answer "loading" | `getCell` synchronous from a cache, `fetch(rows)` asynchronous | `await view(x0, y0, x1, y1)` | Row models, blocks for remote data |
| Taller than the browser allows | Stacked 5,000,000 px spacers, then an offset | Scroll range capped at 8,000,000 px and scaled | Capped at 10,000,000 px (Firefox 5,000,000) and scaled | Container at the browser's maximum, rows shifted |

### Drawing

Glide redraws as little as it can, in this order:

1. **Nothing** if neither the arguments nor the scroll position changed.
2. **Damage**: a set of cells whose data arrived or that animate is drawn alone, clipped to them.
3. **Blit**: when only the scroll position changed, the last frame is copied by the distance scrolled and only the strip that came into view is drawn. It gives up when both axes moved or less than 150 px would be left.
4. **Everything visible**, column by column. Consecutive cells of the same kind share their canvas state (`drawPrep`), since setting a font costs more than drawing a short text.

Text widths are cached by text and font, and the whole cache is dropped at 10,000 entries. A value is cut to `width / 4` characters before it is laid out, so a value of a megabyte costs no more than a short one. Frame time depends on the visible cells only, not on the number of rows.

Its own list of what is left to do includes blitting headers and drawing all cells of a kind together.

### Scroll position

A scrollbar can't address every row once there are more rows than pixels. With 30 px rows and a range of 8,000,000 px, HighTable's scale factor is 1,250 rows a pixel at 10 billion rows. Scaling alone makes the wheel skip rows, which AG Grid documents as unavoidable. Glide and HighTable avoid it by keeping two scroll modes apart:

- **Local**: the wheel, keys and short distances (HighTable: up to 500 rows; Glide: up to 2,000 px per event) move by exact pixels, and the scrollbar hardly moves.
- **Global**: dragging the scrollbar's thumb, or a jump, sets the position as a share of the whole.

Precision matters too. A 32-bit float has 24 bits of mantissa, so positions in pixels lose whole pixels from 16.7 million on, which is 600,000 rows of 28 px. JavaScript's numbers are doubles and don't have this problem.

### Loading

- The visible range is requested, and what is missing is drawn as a placeholder. The grid never waits for data to scroll.
- Data sources keep blocks of rows and evict those far from the view. Glide drops per-cell state as soon as a cell leaves the window.
- Perspective's engine keeps the table and its sorted, filtered or pivoted view. The viewer only ever asks for a rectangle of rows and columns.
- While the thumb is dragged, requests for positions already left behind are wasted. Only the latest range matters.

### Sorting, filtering and searching

A grid that holds part of the rows can't do these. Perspective and database clients compute them where the data is and hand the grid a new view with its own row count.

## Design for the notebook

Not built yet; statuses are in [research.md](../research.md#scrolling-large-results). The window draws only the visible rows and columns already. It lacks the rows: the engine sends it the first 10,000 as JSON, and sorting, filters, find, pivots and charts work on those.

**The engine keeps results.** A cell's result stays in the engine as the columns that the query produced, in memory or in its spill files, until the cell runs again or is deleted. Running the query again for a page would be slow, may give other rows, and has no order to page by.

**Rows by range.** The window asks for a rectangle: rows `[from, to)` and columns `[left, right)` of a result. The answer is one Arrow record batch.

- Blocks are aligned to 512 rows and 32 columns, so a wide table costs no more than a narrow one.
- Values are cut to 512 bytes in blocks. The full value is requested when it is opened or copied.
- The window keeps blocks around the view up to a byte limit and drops the least recently drawn ones.
- It asks for what is visible first, then ahead in the direction of the scroll. Requests that wait in the engine and are no longer wanted are dropped.
- Ranges are answered while another cell's query runs.

**Views in the engine.** Sort, filters and find make a second table beside the result, with its own row count. Pivots, charts, column profiles and totals are aggregates over it. All are SQL that reads the kept columns directly, without writing them anywhere first. Results small enough to be in the window whole are computed there, as before: each keystroke would otherwise wait for a round trip.

**Scroll position** is a row and an offset in it, in 64 bits. The wheel and keys move by exact points, the thumb by share.

**Transport.** Messages keep their JSON. A message with rows is followed by an Arrow IPC stream of one batch. On the desktop both go through the engine's standard output with their lengths in front. In the browser the engine runs in a worker, and the same bytes are transferred as an `ArrayBuffer`. Types with an exact Arrow counterpart are sent as such, others as text with the SQL type in the field's metadata.

### Not copied

- **Blitting.** The window is redrawn by the GPU from quads and glyphs in an atlas, where copying the last frame saves little. To be decided by measured frame times.
- **Capped scroll ranges.** The window draws its own scrollbar, so there is no element with a maximum height.

## Sources

- [Glide Data Grid](https://github.com/glideapps/glide-data-grid): `data-grid-render.js`, `data-grid-render.blit.js`, `data-grid-lib.js`, `infinite-scroller.js`
- [Virtual scrolling in HighTable](https://rednegra.net/blog/20260212-virtual-scroll/), and its `HighTable.js`
- [regular-table](https://github.com/finos/regular-table): `scroll_panel.ts`, `constants.ts`
- [AG Grid: massive row count](https://ag-grid.com/javascript-data-grid/massive-row-count/)
