"""make_local.py SUITE SF DIR EXTENSION: writes the inputs of local_parquet.py, DIR/SUITE-sfSF (Parquet) and DIR/SUITESF.db (DuckDB database).

SUITE is tpch or tpcds, EXTENSION the path of that DuckDB extension. SF10 requires 5.5 GB of disk and takes about 3 minutes."""
import os
import sys

import duckdb

if len(sys.argv) != 5:
    sys.exit(__doc__)
suite, sf, at, extension = sys.argv[1:]
out = f"{at}/{suite}-sf{sf}"
os.makedirs(out, exist_ok=True)
con = duckdb.connect(f"{at}/{suite}{sf}.db")
con.execute(f"LOAD '{extension}'")
con.execute(f"CALL {'dbgen' if suite == 'tpch' else 'dsdgen'}(sf={sf})")
for (table,) in con.execute("SELECT table_name FROM duckdb_tables()").fetchall():
    con.execute(f"COPY {table} TO '{out}/{table}' (FORMAT parquet, COMPRESSION zstd, FILE_SIZE_BYTES '128MB')")
