# days_mk.py OUT: a table of 6M rows over 98 days in 14 files, in three layouts: `by_day` partitioned by a DATE column, `sorted_day`
# sorted by it without partitions, `by_ts` partitioned by the day of a TIMESTAMP. For scans that a small relation of dates bounds
# (`range_joins.py` checks their answers). Needs pyiceberg.
import datetime as dt, numpy as np, pyarrow as pa, pyarrow.parquet as pq, os, shutil, sys
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.transforms import DayTransform, IdentityTransform
W = os.path.abspath(sys.argv[1]); os.makedirs(W, exist_ok=True)
cat = SqlCatalog('x', uri=f'sqlite:///{W}/cat.db', warehouse=f'file://{W}'); cat.create_namespace('m')
g = np.random.default_rng(3); DAYS, PER, FILES = 98, 61_440, 14; DAY = 86_400_000_000
first = (dt.date(2026, 3, 1) - dt.date(1970, 1, 1)).days
for name in 'by_day', 'sorted_day', 'by_ts':
    T = None
    per = 1 if name != 'sorted_day' else DAYS // FILES
    for lo in range(0, DAYS, per):
        n = PER * per
        d = np.sort(g.integers(lo, lo + per, n)) + first
        t = pa.table({'id': pa.array(g.integers(0, 1 << 60, n)), 'day': pa.array(d.astype('int32'), pa.date32()), 'ts': pa.array(d * DAY + g.integers(0, DAY, n), pa.timestamp('us')),
                      'kind': pa.array([f'k{x}' for x in range(20)]).take(pa.array(g.integers(0, 20, n))), 'amount': pa.array(g.random(n)), 'note': pa.array([f'{x:016x}' for x in g.integers(0, 1 << 60, n)])})
        if T is None:
            T = cat.create_table(f'm.{name}', t.schema, location=f'file://{W}/{name}')
            if name != 'sorted_day':
                with T.update_spec() as u: u.add_field('day', IdentityTransform(), 'day') if name == 'by_day' else u.add_field('ts', DayTransform(), 'ts_day')
        os.makedirs(f'{W}/{name}/data', exist_ok=True)
        pq.write_table(t, f'{W}/{name}/data/{lo}.parquet', compression='zstd', row_group_size=100_000)
    T.add_files([f'{W}/{name}/data/{lo}.parquet' for lo in range(0, DAYS, per)])
    md = cat.load_table(f'm.{name}').metadata_location.replace('file://', '')
    shutil.copy(md, f'{W}/{name}/metadata/v1.metadata.json'); open(f'{W}/{name}/metadata/version-hint.text', 'w').write('1')
