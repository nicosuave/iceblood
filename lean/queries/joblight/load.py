"""load.py CSV_DIR OUT_DIR: writes the columns that the queries read as little-endian int32, a row at a time.
The CSVs are those of https://event.cwi.nl/da/job/imdb.tgz. Titles without a year are left out, as in the LeanDB paper."""
import pathlib, sys
import duckdb, numpy

# Positions of the columns in the files, which have no header.
TABLES = {
    "title": ("column00, column04", "column04 is not null", 12),
    "cast_info": ("column2, column0", "true", 7),
    "movie_companies": ("column1, column0", "true", 5),
    "movie_info": ("column1, column0, column2", "true", 5),
    "movie_info_idx": ("column1, column0, column2", "true", 5),
    "movie_keyword": ("column1, column0", "true", 3),
}
source, out = map(pathlib.Path, sys.argv[1:])
for table, (columns, where, n) in TABLES.items():
    digits = 2 if n > 10 else 1
    names = {f"column{i:0{digits}}": "varchar" for i in range(n)}
    for c in columns.split(", "):
        names[c] = "integer"
    rows = duckdb.sql(f"""select {columns} from read_csv('{source}/{table}.csv', header = false, delim = ',', quote = '"', escape = '\\',
        columns = {names}) where {where}""").fetchnumpy()
    numpy.column_stack([numpy.ma.getdata(c) for c in rows.values()]).astype("<i4").tofile(out / f"{table}.bin")
    print(table, len(next(iter(rows.values()))))
