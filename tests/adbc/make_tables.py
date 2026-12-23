"""Writes the tables that check_server.py reads.

    python make_tables.py DIRECTORY

DIRECTORY gets `warehouse` with the Iceberg tables `items` (2 million rows) and `sales.orders`
(1,000 rows), and `items.parquet` with the same rows as `items` to compare with.
"""
import pathlib
import sys

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog

ROWS = 2_000_000
root = pathlib.Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(1)
modes = np.array(["AIR", "MAIL", "SHIP", "RAIL", None], dtype=object)
items = pa.table({
    "id": pa.array(np.arange(ROWS)),
    "qty": pa.array(rng.integers(0, 5000, ROWS)).cast(pa.decimal128(19, 0)).cast(pa.decimal128(12, 2)),
    "price": pa.array(rng.random(ROWS) * 100),
    "day": pa.array(rng.integers(0, 3000, ROWS).astype("int32")).cast(pa.date32()),
    "ts": pa.array(rng.integers(0, 10**15, ROWS)).cast(pa.timestamp("us")),
    "mode": pa.array(modes[rng.integers(0, 5, ROWS)]),
    "flag": pa.array(rng.integers(0, 2, ROWS).astype(bool)),
})
pq.write_table(items, root / "items.parquet")
catalog = SqlCatalog("checks", uri=f"sqlite:///{root}/catalog.db", warehouse=f"file://{root}/warehouse")
catalog.create_namespace("n")
for name, rows in {"items": items, "sales/orders": items.slice(0, 1000)}.items():
    location = root / "warehouse" / name
    table = catalog.create_table(("n", location.name), schema=items.schema, location=f"file://{location}")
    table.append(rows)
    # iceblood finds a table's current metadata in a directory by this file.
    current = pathlib.Path(table.metadata_location).name.removesuffix(".metadata.json")
    (location / "metadata" / "version-hint.text").write_text(current)
