"""Results as text, for a prompt."""

MOST_WIDTH = 40
NUMBERS = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "FLOAT", "DOUBLE", "DECIMAL")


def _cell(value):
    text = "NULL" if value is None else str(value).replace("\n", "\\n")
    return text if len(text) <= MOST_WIDTH else text[: MOST_WIDTH - 1] + "…"


def table_text(names, types, rows, total):
    cells = [[_cell(v) for v in row] for row in rows]
    heads = [_cell(n) for n in names]
    kinds = [_cell(t.lower()) for t in types]
    widths = [max(map(len, column)) for column in zip(heads, kinds, *cells)]
    right = [t.startswith(NUMBERS) and not t.endswith("]") for t in types]

    def line(left, middle, end):
        return left + middle.join("─" * (w + 2) for w in widths) + end

    def row(values):
        return "│" + "│".join(f" {v:>{w}} " if r else f" {v:<{w}} " for v, w, r in zip(values, widths, right)) + "│"

    out = [line("┌", "┬", "┐"), row(heads), row(kinds), line("├", "┼", "┤")]
    out += [row(r) for r in cells]
    out.append(line("└", "┴", "┘"))
    out.append(f"{total} row{'' if total == 1 else 's'}" + (f" ({len(rows)} shown)" if len(rows) < total else ""))
    return "\n".join(out)
