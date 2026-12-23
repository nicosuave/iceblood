"""skewed_mk.py FROM TO: the TPC-H lake FROM with a few keys far more common than others, in the new folder TO.

4 in 10 orders are from ten customers and 4 in 10 lineitems are of ten parts, as in the benchmark's `skewed`
layout (pkg/bench/lakes.blood). The other tables are links to FROM's."""
import glob
import os
import shutil
import sys

import duckdb
from pyiceberg.catalog.sql import SqlCatalog

given, made = (os.path.abspath(p) for p in sys.argv[1:3])
HOT = '(l_orderkey * 7 + l_linenumber) % 10 < 4'
PART = '1 + (l_orderkey // 3 + l_linenumber) % 10'
CHANGED = {
    'orders': 'if(o_orderkey // 8 % 10 < 4, 1 + o_orderkey % 10, o_custkey)::BIGINT AS o_custkey',
    # Part p up to 10 has supplier p + 1, so each lineitem still has its row in partsupp.
    'lineitem': f'if({HOT}, {PART}, l_partkey)::BIGINT AS l_partkey, if({HOT}, {PART} + 1, l_suppkey)::BIGINT AS l_suppkey',
}
os.makedirs(made)
catalog = SqlCatalog('x', uri=f'sqlite:///{made}/cat.db', warehouse=f'file://{made}')
catalog.create_namespace('m')
con = duckdb.connect()
for name in sorted(os.listdir(given)):
    if not os.path.isdir(f'{given}/{name}/data'): continue
    if name not in CHANGED:
        os.symlink(f'{given}/{name}', f'{made}/{name}')
        continue
    table = None
    for file in sorted(glob.glob(f'{given}/{name}/data/**/*.parquet', recursive=True)):
        rows = con.execute(f"SELECT * REPLACE ({CHANGED[name]}) FROM '{file}'").to_arrow_table()
        table = table or catalog.create_table(f'm.{name}', rows.schema, location=f'file://{made}/{name}')
        table.append(rows)
    shutil.copy(table.metadata_location.replace('file://', ''), f'{made}/{name}/metadata/v1.metadata.json')
    with open(f'{made}/{name}/metadata/version-hint.text', 'w') as hint: hint.write('1')
