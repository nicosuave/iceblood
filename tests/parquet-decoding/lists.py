"""lists.py BINARY: strings in lists and structs in DELTA_LENGTH_BYTE_ARRAY, with nulls and empty lists, in both page versions
and in pages from 2 kB to a whole row group. Compares answers with DuckDB and ends with an error when one differs."""
import subprocess, sys, tempfile
import duckdb, pyarrow.parquet as pq

QUERIES = (
    "SELECT count(*), sum(len(t)), max(t[1]), min(t[2]), sum(length(t[2])), max(s.a) FROM X",
    "SELECT count(x), sum(length(x)), max(x), min(x) FROM (SELECT unnest(t) x FROM X WHERE i % 3 = 1)",
    "SELECT sum(length(t[3])), max(t[3]) FROM X WHERE i % 1000 = 3",
    "SELECT max(t[1]), min(s.a) FROM X WHERE i BETWEEN 300000 AND 300100",
)
con = duckdb.connect()
bad = 0
with tempfile.TemporaryDirectory() as folder:
    plain, path = folder + "/plain.parquet", folder + "/lengths.parquet"
    con.execute(f"""COPY (SELECT i, CASE WHEN i % 11 = 0 THEN NULL WHEN i % 7 = 0 THEN [] ELSE
        ['k' || hash(i)::VARCHAR, CASE WHEN i % 5 = 0 THEN NULL ELSE repeat('z', (i % 40)::INT) || i END, 'u' || (i * 31)] END t,
        {{'a': 's' || hash(i + 1), 'b': [i]}} s FROM range(700000) r(i)) TO '{plain}'""")
    table = pq.read_table(plain)
    for version in ("1.0", "2.0"):
        for size in (2000, 1 << 20, 1 << 26):
            pq.write_table(table, path, use_dictionary=False, compression="snappy" if size == 2000 else "none", data_page_version=version,
                           column_encoding={"t.list.element": "DELTA_LENGTH_BYTE_ARRAY", "s.a": "DELTA_LENGTH_BYTE_ARRAY"}, data_page_size=size,
                           write_batch_size=1 << 20 if size > 1 << 20 else 1024, row_group_size=700000, write_page_index=size == 2000)
            for q in QUERIES:
                sql = q.replace("X", f"'{path}'")
                got = subprocess.run([sys.argv[1], "--no-init", sql], capture_output=True, text=True)
                want = ",".join(str(x) for x in con.execute(sql).fetchall()[0])
                if (got.stdout.split("\n") + [""])[1] != want:
                    bad += 1
                    print("DIFFERS", version, size, q, want, got.stdout, got.stderr)
print(f"{bad} of {6 * len(QUERIES)} answers differ")
sys.exit(bad > 0)
