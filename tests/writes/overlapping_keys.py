"""INSERT OR IGNORE and ON CONFLICT DO NOTHING into tables with two or three keys that overlap, against a model that takes the rows one by one:

    overlapping_keys.py ICEBLOOD SEED [TABLES]

Some inputs have up to 150,000 rows and as little as 2 MB of memory. 50 tables take about a minute.
"""

import os
import pathlib
import random
import sys
import tempfile

import pyarrow as pa
import pyarrow.parquet as pq

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

R = random.Random(int(sys.argv[2]))
N = int(sys.argv[3]) if len(sys.argv) > 3 else 50
ok = 0
for n in range(N):
    d = tempfile.mkdtemp()
    kw = {"memory": R.choice([2, 5, 20, 200])}
    c = iceblood.connect(folder=d, init=False, workers=R.choice([1, 2, 4]), **kw)
    big = R.random() < 0.2
    ncol = R.randint(2, 4)
    names = "abcd"[:ncol]
    keys = [R.sample(names, R.choice([1, 1, 2])) for _ in range(R.randint(2, 3))]
    if len({tuple(sorted(k)) for k in keys}) < len(keys):
        continue
    coll = R.random() < 0.3
    typ = [R.choice(["int", "varchar" + (" collate nocase" if coll else ""), "bigint", "double"]) for _ in names]
    c.execute(f"create table t({', '.join(f'{x} {t}' for x, t in zip(names, typ))}, n int, {', '.join('unique(' + ','.join(k) + ')' for k in keys)})")
    have = []
    dom = R.choice([3, 6, 20]) if not big else R.choice([1000, 200000])
    low = lambda i, v: v.lower() if v is not None and "nocase" in typ[i] else v

    def kv(r, k):
        t = tuple(low(names.index(x), r[names.index(x)]) for x in k)
        return None if None in t else t

    seen = [set() for _ in keys]
    for step in range(2 if big else 6):
        m = R.choice([60000, 150000]) if big else R.randint(1, 30)
        rows = []
        for i in range(m):
            r = []
            for j, t in enumerate(typ):
                v = R.randrange(dom)
                r.append(None if R.random() < 0.08 else (R.choice("aAbB") + str(v) if "varchar" in t else float(v) if t == "double" else v))
            rows.append(tuple(r) + (i,))
        base = [t.split()[0] for t in typ]
        sh = rows[:]
        R.shuffle(sh)
        ty = {"int": pa.int32(), "varchar": pa.string(), "bigint": pa.int64(), "double": pa.float64()}
        pq.write_table(
            pa.table({**{x: pa.array([r[j] for r in sh], ty[base[j]]) for j, x in enumerate(names)}, "n": pa.array([r[-1] for r in sh], pa.int32())}),
            f"{d}/x.parquet",
            row_group_size=20000,
        )
        acc = []
        for r in rows:
            ks = [kv(r, k) for k in keys]
            if any(x is not None and x in s for x, s in zip(ks, seen)):
                continue
            for x, s in zip(ks, seen):
                if x is not None:
                    s.add(x)
            acc.append(r)
        have += acc
        q = (
            f"insert or ignore into t select * from '{d}/x.parquet' order by n"
            if R.random() < 0.5
            else f"insert into t select * from '{d}/x.parquet' order by n on conflict do nothing"
        )
        g = c.execute(q).fetchall()
        assert g[0][0] == len(acc), (n, big, dom, typ, keys, g, len(acc))
        got = sorted(map(repr, c.execute("select * from t").fetchall()))
        assert got == sorted(map(repr, have)), (n, keys, typ)
        ok += 1
print("ok", ok)
