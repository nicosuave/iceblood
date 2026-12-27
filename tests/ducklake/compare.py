"""Compares iceblood's DuckLake reader with DuckDB's ducklake extension on random catalogs.

    python3 tests/ducklake/compare.py ICEBLOOD [--postgres 'host=... port=... user=... dbname=...'] [--rounds N] [--seed N]

Each round writes a catalog with DuckDB (SQLite, or PostgreSQL in a schema of its own): inserts that are inlined and
ones that aren't, deletes, updates, partitions, columns added, dropped, renamed and widened, compaction, flushes and
expired snapshots. After each few steps both engines answer the same queries, now and at older snapshots.
Needs the Python package duckdb with its extensions ducklake, sqlite and postgres.
"""
import argparse, os, random, shutil, subprocess, tempfile
import duckdb

TYPES = {
    "INTEGER": lambda r: str(r.randint(-1000, 1000)),
    "BIGINT": lambda r: str(r.choice([r.randint(-10**15, 10**15), r.randint(0, 9)])),
    "SMALLINT": lambda r: str(r.randint(-300, 300)),
    "UTINYINT": lambda r: str(r.randint(0, 255)),
    "UBIGINT": lambda r: str(r.choice([2**64 - 1, r.randint(0, 50)])),
    "HUGEINT": lambda r: str(r.choice([2**100, -(2**90), r.randint(-5, 5)])),
    "DOUBLE": lambda r: r.choice(["'nan'::DOUBLE", "'inf'::DOUBLE", "'-inf'::DOUBLE", "-0.0", str(r.uniform(-5, 5)), "1e300"]),
    "FLOAT": lambda r: r.choice(["'nan'::FLOAT", "0.1::FLOAT", str(r.randint(-9, 9))]),
    "DECIMAL(9,2)": lambda r: f"{r.randint(-99999, 99999) / 100:.2f}",
    "DECIMAL(30,5)": lambda r: f"{r.randint(-10**20, 10**20)}.{r.randint(0, 99999):05d}",
    "VARCHAR": lambda r: "'" + r.choice(["", "a", "é", "NULL", "\\x41", "it''s", "x" * 300, "zz", "' || chr(0) || '", "日本", "a,b\"c", str(r.randint(0, 99))]) + "'",
    "BLOB": lambda r: r.choice(["'\\x00\\xFF'::BLOB", "''::BLOB", "'abc'::BLOB"]),
    "BOOLEAN": lambda r: r.choice(["true", "false"]),
    "DATE": lambda r: r.choice(["'infinity'::DATE", "'0044-03-15 (BC)'::DATE", "'12000-01-01'::DATE"]) if r.random() < 0.1 else f"DATE '{r.choice(['1969-12-31', '2024-02-29', '0044-03-15'])}' + {r.randint(0, 800)}",
    "TIME": lambda r: f"TIME '{r.randint(0, 23):02d}:{r.randint(0, 59):02d}:01.5'",
    "TIMESTAMP": lambda r: "'-infinity'::TIMESTAMP" if r.random() < 0.05 else f"TIMESTAMP '{r.randint(1960, 2030)}-{r.randint(1, 12):02d}-{r.randint(1, 28):02d} {r.randint(0, 23):02d}:01:02.{r.randint(0, 999999):06d}'",
    "TIMESTAMPTZ": lambda r: f"TIMESTAMPTZ '{r.randint(1960, 2030)}-0{r.randint(1, 9)}-11 0{r.randint(0, 9)}:01:02+00'",
    "TIMESTAMP_NS": lambda r: f"TIMESTAMP_NS '{r.randint(1980, 2030)}-01-02 03:04:05.{r.randint(0, 999999999):09d}'",
    "TIMESTAMP_S": lambda r: f"TIMESTAMP_S '{r.randint(1980, 2030)}-01-02 03:04:05'",
    "UUID": lambda r: f"'{r.getrandbits(128):032x}'::UUID",
    "INTEGER[]": lambda r: r.choice(["[]", "[1,NULL,3]", "[7]"]),
    "STRUCT(a INTEGER, b VARCHAR)": lambda r: r.choice(["{'a': 1, 'b': NULL}", "{'a': NULL, 'b': 'q'}"]),
    "FLOAT[]": lambda r: r.choice(["[0.1::FLOAT, 'nan'::FLOAT]", "[NULL]"]),
    "INTERVAL": lambda r: f"INTERVAL '{r.randint(0, 14)} months {r.randint(0, 3)} days {r.randint(0, 9)}.25 seconds'",
    "TIMETZ": lambda r: f"TIMETZ '0{r.randint(0, 9)}:02:03+00'",
    "TIME_NS": lambda r: f"TIME_NS '0{r.randint(0, 9)}:02:03.{r.randint(0, 999999999):09d}'",
    "UHUGEINT": lambda r: r.choice([str(2**120), str(r.randint(0, 50))]),
    "JSON": lambda r: r.choice(["'{\"a\": 1}'", "'[]'", "'\"x\"'"]),
    "VARIANT": lambda r: r.choice(["1::VARIANT", "{'a': 1, 'b': [true]}::VARIANT", "'x'::VARIANT"]),
    "STRUCT(a DOUBLE, l DATE[], s STRUCT(x BLOB))": lambda r: r.choice(["{'a': 0.5, 'l': [DATE '2024-01-01', NULL], 's': {'x': '\\x00'::BLOB}}", "{'a': NULL, 'l': NULL, 's': NULL}"]),
    "MAP(VARCHAR, INTEGER)": lambda r: r.choice(["MAP {'k': 1}", "MAP {'a': NULL, 'b': 2}"]),
}
NESTED = [t for t in TYPES if "(a " in t or "[]" in t or "MAP" in t or t in ("VARIANT", "JSON")]
WIDER = {"SMALLINT": ["INTEGER", "BIGINT"], "INTEGER": ["BIGINT"], "FLOAT": ["DOUBLE"], "UTINYINT": ["UBIGINT"]}
PARTS = {"INTEGER": ["{}", "bucket(4, {})"], "BIGINT": ["{}", "bucket(3, {})"], "VARCHAR": ["{}", "bucket(4, {})"], "BOOLEAN": ["{}"],
         "DATE": ["{}", "year({})", "month({})", "day({})"], "TIMESTAMP": ["year({})", "month({})", "day({})", "hour({})"], "UUID": ["{}"],
         "DECIMAL(9,2)": ["{}"], "DOUBLE": ["{}"], "TIMESTAMPTZ": ["year({})", "day({})"]}


class Round:
    def __init__(self, seed, args):
        self.r, self.seed, self.args = random.Random(seed), seed, args
        self.dir = tempfile.mkdtemp(prefix="ducklake")
        self.log, self.bad, self.asked, self.refused = [], 0, 0, set()
        self.db = duckdb.connect()
        self.db.sql("SET TimeZone='UTC'")
        self.pg = args.postgres
        inline = self.r.choice([0, 10, 10, 100])
        if self.pg:
            self.schema = f"dl{seed}"
            self.db.sql(f"ATTACH '{self.pg}' AS raw (TYPE postgres)")
            self.db.sql(f"DROP SCHEMA IF EXISTS raw.{self.schema} CASCADE")
            self.db.sql(f"CREATE SCHEMA raw.{self.schema}")
            self.target = f"ducklake:postgres:{self.pg}"
            extra = f", META_SCHEMA '{self.schema}'"
        else:
            self.target = f"ducklake:sqlite:{self.dir}/c.sqlite"
            extra = ""
        self.extra = extra
        version = self.r.choice(["1.0", "1.1"])
        enc = ", ENCRYPTED" if self.r.random() < 0.35 else ""
        self.run(f"ATTACH '{self.target}' AS lake (DATA_PATH '{self.dir}/data', DATA_INLINING_ROW_LIMIT {inline}, DUCKLAKE_VERSION '{version}'{enc}{extra})")
        if self.r.random() < 0.5: self.try_run("CALL lake.set_option('write_deletion_vectors', true)")
        self.cols, self.views, self.n = {}, [], 0
        for t in ["t", "u"][: self.r.randint(1, 2)]:
            self.create(t)

    def run(self, q):
        self.log.append(q)
        self.db.sql(q)

    def try_run(self, q):
        try:
            self.run(q)
            return True
        except duckdb.Error as e:
            self.log[-1] = "-- refused: " + self.log[-1][:200] + "  " + str(e).split("\n")[0][:150]
            return False

    def create(self, t):
        self.cols[t] = {"id": "INTEGER"}
        for i in range(self.r.randint(1, 6)):
            self.cols[t][f"c{i}"] = self.r.choice(list(TYPES))
        self.run(f"CREATE TABLE lake.{t} ({', '.join(f'{c} {y}' for c, y in self.cols[t].items())})")

    def rows(self, t, n):
        r, out = self.r, []
        for _ in range(n):
            self.n += 1
            out.append("(" + ", ".join(str(self.n) if c == "id" else "NULL" if r.random() < 0.2 else TYPES[y](r) for c, y in self.cols[t].items()) + ")")
        return ", ".join(out)

    def where(self, t):
        r = self.r
        c = r.choice(list(self.cols[t]))
        y = self.cols[t][c]
        if y in NESTED or r.random() < 0.15:
            return f"{c} IS {r.choice(['', 'NOT '])}NULL"
        if c == "id":
            lo = r.randint(0, self.n + 1)
            return f"id BETWEEN {lo} AND {lo + r.randint(0, 40)}" if r.random() < 0.5 else f"id % {r.randint(2, 7)} = 0"
        return f"{c} {r.choice(['=', '<', '<=', '>', '>=', '<>'])} {TYPES[y](r)}" if r.random() < 0.8 else f"{c} IN ({TYPES[y](r)}, {TYPES[y](r)})"

    def step(self):
        r = self.r
        t = r.choice(list(self.cols))
        k = r.choices(["insert", "big", "delete", "update", "add", "drop", "rename", "widen", "part", "sort", "merge", "flush", "rewrite", "expire", "txn", "nn", "file", "view"],
                      [8, 5, 5, 3, 2, 1, 1, 1, 2, 1, 2, 2, 1, 1, 2, 1, 2, 2])[0]
        if k == "insert": self.run(f"INSERT INTO lake.{t} VALUES {self.rows(t, r.randint(1, 9))}")
        elif k == "big": self.run(f"INSERT INTO lake.{t} VALUES {self.rows(t, r.randint(20, 150))}")
        elif k == "delete": self.try_run(f"DELETE FROM lake.{t} WHERE {self.where(t)}")
        elif k == "update": self.try_run(f"UPDATE lake.{t} SET id = id WHERE {self.where(t)}")
        elif k == "add":
            c, y = f"n{len(self.log)}", r.choice([y for y in TYPES])
            d = "" if y in NESTED or y == "INTERVAL" or r.random() < 0.4 else f" DEFAULT {TYPES[y](r).split('::')[0]}"
            if self.try_run(f"ALTER TABLE lake.{t} ADD COLUMN {c} {y}{d}"): self.cols[t][c] = y
        elif k == "drop" and len(self.cols[t]) > 2:
            c = r.choice([c for c in self.cols[t] if c != "id"])
            if self.try_run(f"ALTER TABLE lake.{t} DROP COLUMN {c}"): del self.cols[t][c]
        elif k == "rename" and len(self.cols[t]) > 1:
            c = r.choice([c for c in self.cols[t] if c != "id"])
            n = r.choice([f"r{len(self.log)}", "c0", "Größe"])
            if n not in self.cols[t] and self.try_run(f'ALTER TABLE lake.{t} RENAME COLUMN {c} TO "{n}"'):
                self.cols[t] = {(n if x == c else x): y for x, y in self.cols[t].items()}
        elif k == "widen":
            for c, y in self.cols[t].items():
                if y in WIDER:
                    n = r.choice(WIDER[y])
                    if self.try_run(f'ALTER TABLE lake.{t} ALTER COLUMN {c} SET DATA TYPE {n}'): self.cols[t][c] = n
                    break
        elif k == "part":
            cs = [c for c, y in self.cols[t].items() if y in PARTS]
            r.shuffle(cs)
            if r.random() < 0.2: self.try_run(f"ALTER TABLE lake.{t} RESET PARTITIONED BY")
            else: self.try_run(f"ALTER TABLE lake.{t} SET PARTITIONED BY ({', '.join(r.choice(PARTS[self.cols[t][c]]).format(c) for c in cs[:r.randint(1, 2)])})")
        elif k == "merge": self.try_run("CALL ducklake_merge_adjacent_files('lake')")
        elif k == "flush": self.try_run("CALL ducklake_flush_inlined_data('lake')")
        elif k == "rewrite": self.try_run("CALL ducklake_rewrite_data_files('lake', delete_threshold => 0.1)")
        elif k == "expire":
            v = self.db.sql("SELECT max(snapshot_id) FROM ducklake_snapshots('lake')").fetchall()[0][0]
            self.try_run(f"CALL ducklake_expire_snapshots('lake', versions => [{', '.join(str(x) for x in range(max(0, v - 6), v - 3))}])")
            self.try_run("CALL ducklake_cleanup_old_files('lake', cleanup_all => true)")
        elif k == "txn":
            self.run("BEGIN")
            ok = all(self.try_run(q) for q in [f"INSERT INTO lake.{t} VALUES {self.rows(t, r.randint(1, 30))}", f"DELETE FROM lake.{t} WHERE {self.where(t)}", f"INSERT INTO lake.{t} VALUES {self.rows(t, 3)}"])
            self.try_run("COMMIT" if ok else "ROLLBACK")
        elif k == "file": self.add_file(t)
        elif k == "nn": self.try_run(f"ALTER TABLE lake.{t} ALTER COLUMN id SET NOT NULL")
        elif k == "sort": self.try_run(f"ALTER TABLE lake.{t} SET SORTED BY (id)")
        elif k == "view":
            vn = r.choice(["v0", "v1"])
            aliases = ' ("v_id", "v_cnt")' if r.random() < 0.4 else ""
            if aliases:
                q = f"CREATE OR REPLACE VIEW lake.{vn}{aliases} AS SELECT id, id + 1 FROM lake.{t} WHERE id > {r.randint(0, max(1, self.n // 2))}"
            else:
                q = f"CREATE OR REPLACE VIEW lake.{vn} AS SELECT id FROM lake.{t} WHERE id % {r.randint(2, 5)} = 0"
            if self.try_run(q) and vn not in self.views: self.views.append(vn)

    def add_file(self, t):
        """Adds a Parquet file made elsewhere, which may have field ids of its own, miss columns or have some in its path."""
        r = self.r
        cs = [c for c in self.cols[t] if c == "id" or r.random() < 0.8]
        rows = ", ".join("(" + ", ".join(str(self.n + i) if c == "id" else "NULL" if r.random() < 0.2 else TYPES[self.cols[t][c]](r) for c in cs) + ")" for i in range(1, 9))
        self.n += 9
        picked = ", ".join(f'"{c}"::{self.cols[t][c]} AS "{c}"' for c in cs)
        names = ", ".join(f'"{c}"' for c in cs)
        d = f"{self.dir}/in{len(self.log)}"
        os.makedirs(d)
        where, opts = f"{d}/f.parquet", ""
        hive = [c for c in cs if c != "id" and self.cols[t][c] in ("INTEGER", "VARCHAR", "DATE", "BOOLEAN")]
        if hive and r.random() < 0.4:
            where, opts = d, f", PARTITION_BY (\"{hive[0]}\")"
        elif r.random() < 0.4:
            ids = r.sample(range(1, 30), len(cs))
            if not any(self.cols[t][c] in NESTED for c in cs): opts = ", FIELD_IDS {" + ", ".join(f"'{c}': {i}" for c, i in zip(cs, ids)) + "}"
        if self.try_run(f"COPY (SELECT {picked} FROM (VALUES {rows}) v({names})) TO '{where}' (FORMAT parquet{opts})"):
            glob = where if where.endswith("parquet") else f"{d}/**/*.parquet"
            self.try_run(f"CALL ducklake_add_data_files('lake', '{t}', '{glob}', allow_missing => true, hive_partitioning => {'false' if where.endswith('parquet') else 'true'})")

    def questions(self):
        r, out = self.r, []
        snaps = [x[0] for x in self.db.sql("SELECT snapshot_id FROM ducklake_snapshots('lake')").fetchall()]
        for _ in range(8):
            t = r.choice(list(self.cols))
            at, cols = "", self.cols[t]
            if r.random() < 0.35:
                at = f" AT (VERSION => {r.choice(snaps)})"
                try:
                    cols = {c: y for c, y in zip(*self.kinds(f"lake.{t}{at}"))}
                except duckdb.Error:
                    continue
            src = f"lake.{t}{at}"
            w = self.where(t) if not at else r.choice(["id > 20", "id < 15", "true"])
            text = ", ".join(f"""coalesce(CAST("{c}" AS VARCHAR), '<null>')""" for c in cols)
            plain = [c for c, y in cols.items() if not (y in NESTED or y.startswith(("STRUCT", "MAP")) or y.endswith("[]"))]
            c = r.choice(plain)
            q = r.choice([
                f"SELECT {text} FROM {src} ORDER BY ALL",
                f"SELECT {text} FROM {src} WHERE {w} ORDER BY ALL",
                f"SELECT count(*) FROM {src}",
                f"SELECT count(*), count(\"{c}\"), coalesce(CAST(min(id) AS VARCHAR), '<null>'), coalesce(CAST(max(id) AS VARCHAR), '<null>') FROM {src} WHERE {w}",
                f"SELECT coalesce(CAST(min(\"{c}\") AS VARCHAR), '<null>'), coalesce(CAST(max(\"{c}\") AS VARCHAR), '<null>'), count(\"{c}\") FROM {src}",
                f"SELECT coalesce(CAST(\"{c}\" AS VARCHAR), '<null>'), count(*) FROM {src} GROUP BY \"{c}\" ORDER BY ALL",
                f"SELECT id FROM {src} ORDER BY id DESC LIMIT 5",
                f"SELECT coalesce(CAST(\"{c}\" AS VARCHAR), '<null>') FROM {src} ORDER BY \"{c}\" NULLS LAST LIMIT 3",
            ])
            out.append(q)
        for vn in self.views:
            out.append(f"SELECT * FROM lake.{vn} ORDER BY ALL")
            if snaps:
                out.append(f"SELECT * FROM lake.{vn} AT (VERSION => {r.choice(snaps)}) ORDER BY ALL")
        return out

    def kinds(self, src):
        d = self.db.sql(f"SELECT * FROM {src} LIMIT 0")
        return d.columns, [str(x) for x in d.dtypes]

    def ask(self, qs):
        import csv, io
        attach = f"SET TimeZone='UTC'; ATTACH '{self.target}' AS lake (TYPE ducklake{self.extra})"
        p = subprocess.run([self.args.iceblood, "--no-init", "--mode", "csv", "; ".join([attach] + [q + "; SELECT '@@' AS mark" for q in qs])], capture_output=True, text=True, timeout=120)
        parts, cur = [], []
        for row in csv.reader(io.StringIO(p.stdout)):
            row = row or [""]
            if row == ["mark"]: continue
            if row == ["@@"]:
                parts.append(cur[1:])
                cur = []
            else: cur.append(row)
        return parts, p.stderr.strip()

    def check(self):
        qs = self.questions()
        want = []
        for q in list(qs):
            try: want.append([[str(v) for v in row] for row in self.db.sql(q).fetchall()])
            except duckdb.Error: qs.remove(q)
        got, err = self.ask(qs)
        if len(got) != len(qs):
            got = []
            for q in qs:
                g, err = self.ask([q])
                got.append(g[0] if g else "error: " + err)
        for q, w, g in zip(qs, want, got):
            self.asked += 1
            if g == w: continue
            self.bad += 1
            head = f"seed {self.seed}: {q}"
            print(head[:600])
            if isinstance(g, str): print("  iceblood:", g[:300])
            else:
                a, b = [x for x in w if x not in g], [x for x in g if x not in w]
                print(f"  {len(w)} rows in DuckDB, {len(g)} in iceblood; only DuckDB {str(a[:2])[:400]}; only iceblood {str(b[:2])[:400]}")
            if self.args.verbose: print("\n".join("    " + x[:300] for x in self.log))
            if self.bad >= 3: return


def main():
    a = argparse.ArgumentParser()
    a.add_argument("iceblood")
    a.add_argument("--postgres")
    a.add_argument("--rounds", type=int, default=20)
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--steps", type=int, default=24)
    a.add_argument("--verbose", action="store_true")
    a.add_argument("--keep", action="store_true")
    args = a.parse_args()
    asked = bad = 0
    for seed in range(args.seed, args.seed + args.rounds):
        one = Round(seed, args)
        for i in range(args.steps):
            one.step()
            if i % 6 == 5: one.check()
            if one.bad: break
        asked, bad = asked + one.asked, bad + one.bad
        one.db.close()
        if args.keep: print(one.dir)
        else: shutil.rmtree(one.dir)
    print(f"{asked} queries, {bad} different")
    raise SystemExit(bad > 0)


if __name__ == "__main__":
    main()
