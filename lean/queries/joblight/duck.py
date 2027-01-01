"""duck.py DIR [RUNS [QUERY...]]: the same queries in DuckDB, in memory on one thread, over the columns that load.py wrote.
Prints row counts and sums to compare, and microseconds of wall and CPU time until all rows are materialized. Needs DuckDB 2."""
import pathlib, sys, time
import duckdb, numpy

COLUMNS = {
    "title": ("id", "production_year"), "cast_info": ("movie_id", "id"), "movie_companies": ("movie_id", "id"),
    "movie_info": ("movie_id", "id", "info_type_id"), "movie_info_idx": ("movie_id", "id", "info_type_id"), "movie_keyword": ("movie_id", "id"),
}
QUERIES = {
    "q30": """select t.id a, ci.id b, mc.id c from title t, cast_info ci, movie_companies mc
        where t.id = mc.movie_id and t.id = ci.movie_id and t.production_year > 1990""",
    "q46": """select t.id a, mi.id b, mi_idx.id c, ci.id d from title t, movie_info mi, movie_info_idx mi_idx, cast_info ci
        where t.id = mi.movie_id and t.id = mi_idx.movie_id and t.id = ci.movie_id and mi.info_type_id = 3
          and mi_idx.info_type_id = 101 and t.production_year > 2008 and t.production_year < 2014""",
    "q61": """select t.id a, mi.id b, mi_idx.id c, ci.id d, mk.id e
        from title t, movie_info mi, movie_info_idx mi_idx, cast_info ci, movie_keyword mk
        where t.id = mi.movie_id and t.id = mi_idx.movie_id and t.id = ci.movie_id and t.id = mk.movie_id
          and mi.info_type_id = 3 and mi_idx.info_type_id = 100""",
}
folder = pathlib.Path(sys.argv[1])
runs = int(sys.argv[2]) if len(sys.argv) > 2 else 3
db = duckdb.connect()
print("duckdb", duckdb.__version__, flush=True)
db.execute("set threads = 1")
db.execute("set enable_progress_bar = false")
for table, columns in COLUMNS.items():
    data = numpy.fromfile(folder / f"{table}.bin", "<i4").reshape(-1, len(columns))
    view = {c: data[:, i].copy() for i, c in enumerate(columns)}
    db.execute(f"create table {table} as select * from view")
for name, sql in QUERIES.items():
    if sys.argv[3:] and name not in sys.argv[3:]:
        continue
    rows, total = db.execute(f"select count(*), sum(a::hugeint) + sum({') + sum('.join('bcde'[:sql.split('from')[0].count(',')])}) from ({sql})").fetchall()[0]
    for _ in range(runs):
        since, cpu = time.perf_counter(), time.process_time()
        result = db.sql(sql).materialize()
        took, cpu = time.perf_counter() - since, time.process_time() - cpu
        del result
        print(name, rows, total, round(took * 1e6), round(cpu * 1e6), flush=True)
