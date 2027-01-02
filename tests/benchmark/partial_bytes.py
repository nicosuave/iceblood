"""Measure uncompressed Arrow IPC bytes for a gather on one machine.

Run with iceblood 0.4.0 and pyarrow 27.0.0. Each task scans a disjoint
group of files. The second aggregation reads only the decoded partials.
"""
from pathlib import Path
from tempfile import TemporaryDirectory

import iceblood
import pyarrow as pa


def transfer(table):
    out = pa.BufferOutputStream()
    with pa.ipc.new_stream(out, table.schema) as writer:
        writer.write_table(table.combine_chunks())
    data = out.getvalue()
    return data.size, pa.ipc.open_stream(data).read_all()


def experiment(conn, worker, root):
    for f in range(8):
        conn.sql(f"""
            COPY (SELECT i AS id, CASE WHEN i % 17 = 0 THEN NULL
                         ELSE (i * 31 + {f}) % 10007 END AS x
                  FROM range(262144) t(i))
            TO '{root}/{f}.parquet' (FORMAT PARQUET)
        """).fetchall()

    print("groups tasks partial_rows ipc_bytes")
    for groups in (16, 4096, 262144):
        query = f"""
            SELECT id % {groups} AS k, count(*) AS n, count(x) AS nx,
                   sum(x) AS sx, min(x) AS lo, max(x) AS hi
            FROM '{{files}}' GROUP BY k
        """
        expected = conn.sql(query.format(files=f"{root}/*.parquet") + " ORDER BY k").arrow()
        for tasks in (2, 8):
            parts = []
            total = 0
            width = 8 // tasks
            for start in range(0, 8, width):
                pattern = str(start) if width == 1 else f"[{start}-{start + width - 1}]"
                files = f"{root}/{pattern}.parquet"
                size, part = transfer(worker.sql(query.format(files=files)).arrow())
                total += size
                parts.append(part)
            partials = pa.concat_tables(parts)
            conn.register("partials", partials)
            # SQL SUM widens a BIGINT. Preserve the original COUNT result types.
            actual = conn.sql("""
                SELECT k, sum(n)::BIGINT AS n, sum(nx)::BIGINT AS nx, sum(sx) AS sx,
                       min(lo) AS lo, max(hi) AS hi
                FROM partials GROUP BY k ORDER BY k
            """).arrow()
            conn.unregister("partials")
            if len(expected) != groups or len(partials) != groups * tasks or not actual.equals(expected):
                raise ValueError(f"gather mismatch for {groups} groups and {tasks} tasks")
            print(groups, tasks, len(partials), total)


if __name__ == "__main__":
    with TemporaryDirectory(dir=".") as folder, iceblood.connect(init=False, workers=2) as connection:
        with iceblood.connect(init=False, workers=2) as worker:
            experiment(connection, worker, Path(folder).resolve().as_posix().replace("'", "''"))
