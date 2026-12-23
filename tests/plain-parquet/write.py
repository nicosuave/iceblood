"""Writes files with iceblood's COPY and reads them with DuckDB and pyarrow. Names of files and what happens to those
that are there already are compared with DuckDB's COPY.

    python3 write.py path/to/iceblood [path/to/s3sim]

With s3sim (apps/s3sim), files are also written to a simulated S3.
"""

import glob
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import duckdb
import pyarrow.parquet as pq

import data

CODECS = {"uncompressed": "UNCOMPRESSED", "snappy": "SNAPPY", "gzip": "GZIP", "zstd": "ZSTD", "lz4_raw": "LZ4_RAW"}
SOURCES = ["types/arrow", "types/v2", "types/duck", "nulls/1", "empty/0", "dup/names"]
UUID = re.compile("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")

# Runs of statements in one directory. Both engines have to fail at the same ones and leave the same files.
RUNS = [
    ["copy {t} to '{d}/a.parquet'", "copy (select g from {t}) to '{d}/a.parquet' (compression zstd)"],
    *[["copy (select %s, g0 from {t}) to '{d}/p' (format parquet, partition_by (%s))" % (c, c)] for c in "g day ts d f dc b s big tm n".split()],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g, b))"],
    ["copy (select g, b, s from {t}) to '{d}/p' (format parquet, partition_by (b, g), write_partition_columns)"],
    ["copy (select g, b from {t}) to '{d}/p' (format parquet, partition_by (b, g))"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (nope))"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g))", "copy {t} to '{d}/p' (format parquet, partition_by (g))"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g))", "copy {t} to '{d}/p' (format parquet, partition_by (b), overwrite)"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g))", "copy {t} to '{d}/p' (format parquet, partition_by (b), overwrite_or_ignore)"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g))", "copy {t} to '{d}/p' (format parquet, partition_by (g), append)"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g), hive_file_pattern false)"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g), filename_pattern 'x_{{i}}_y', file_extension 'pq')"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g), filename_pattern 'x')"],
    ["copy {t} to '{d}/p' (format parquet, partition_by (g), filename_pattern 'x', append)"],
    ["copy {t} to '{d}/p' (format parquet, row_groups_per_file 1, row_group_size 122880)"],
    ["copy {t} to '{d}/a.parquet'", "copy {t} to '{d}/a.parquet' (row_groups_per_file 1)"],
    ["copy (select g from {t} where g > 100) to '{d}/none.parquet'"],
    ["copy (select g from {t} where g > 100) to '{d}/none.parquet' (write_empty_file false)"],
    ["copy (select g, s from {t} where g > 100) to '{d}/p' (format parquet, partition_by (g))"],
    ["copy (select 1 as a, 2 as a, 3 as A) to '{d}/a.parquet'"],
    ["copy {t} (s, g) to '{d}/a.parquet'"],
    ["copy {t} to '{d}/a.parquet' (compression bogus)"],
    ["copy {t} to '{d}/a.parquet' (bogus)"],
]

SMALL = """select i::bigint as g0, (i % 3)::int as g, date '2024-01-01' + (i % 2)::int as day,
    timestamp '2024-01-01 10:00:00' + interval 1 hour * (i % 2) as ts, (i % 2) / 4 as d, ((i % 2) / 8)::float as f, (i % 2 + 0.25)::decimal(9, 2) as dc,
    i % 2 = 0 as b, case i % 6 when 0 then null when 1 then '' when 2 then 'a/b c=é%' when 3 then '__HIVE_DEFAULT_PARTITION__' when 4 then 'ü+&?#' else 'x' end as s,
    9000000000 + i % 2 as big, time '10:00:00' + interval 1 minute * (i % 2) as tm, case when i % 2 = 0 then null else 5 end as n from range(24) r(i)"""

BIG = """select i as a, (i * 7919) % 1000003 as l, 'text ' || (i % 5000) as s, md5(i::varchar) || case when i % 3 = 0 then md5((i / 7)::int::varchar) else '' end as rough,
    repeat('ab', (i % 40)::int) as smooth, random() as r, case when i % 10 = 0 then null else i // 1000 end as steps, i % 7 = 0 as flag from range(500000) t(i)"""


class Bench:
    def __init__(self, binary, tmp):
        self.binary, self.tmp, self.bad, self.done = binary, tmp, 0, 0
        self.con = duckdb.connect()
        self.con.execute("set timezone = 'UTC'; set threads = 1")

    def ours(self, q, *options):
        p = subprocess.run([self.binary, *options, q], capture_output=True, text=True, timeout=60)
        return None if p.returncode == 0 else p.stderr.strip().split("\n")[0]

    def rows(self, q):
        return sorted(self.con.cursor().execute("select columns(*)::varchar from (%s)" % q).fetchall(), key=str)

    def check(self, what, a, b):
        self.done += 1
        if a != b:
            self.bad += 1
            a, b = str(a), str(b)
            k = next((i for i in range(min(len(a), len(b))) if a[i] != b[i]), 0)
            print("DIFFERS %s\n    %s\n    iceblood: %s" % (what.replace(self.tmp, "R"), a[max(k - 60, 0):k + 200].replace(self.tmp, "R"), b[max(k - 60, 0):k + 200].replace(self.tmp, "R")))


def types(b, root):
    jobs = [(s, c) for s in SOURCES for c in CODECS]

    def write(job):
        s, c = job
        to = "%s/out/%s-%s.parquet" % (b.tmp, s.replace("/", "-"), c)
        return to, b.ours("copy (select * from '%s/%s.parquet') to '%s' (compression %s, row_group_size 1000)" % (root, s, to, c))

    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(write, jobs))
    for (s, c), (to, err) in zip(jobs, got):
        source = "%s/%s.parquet" % (root, s)
        b.check("%s as %s" % (s, c), None, err)
        if err:
            continue
        b.check("rows of %s as %s" % (s, c), b.rows("from '%s'" % source), b.rows("from '%s'" % to))
        kinds = b.con.execute("select distinct compression from parquet_metadata('%s')" % to).fetchall()
        b.check("codec of %s as %s" % (s, c), [(CODECS[c],)] if kinds else [], kinds)
        # pyarrow has its own reader, and reads the source as another writer made it.
        if s != "dup/names":
            x, y = pq.read_table(source), pq.read_table(to)
            if "id" in x.column_names:
                x, y = x.sort_by("id"), y.sort_by("id")
            for name in x.column_names:
                mine = y[name].to_pylist()
                # Unsigned numbers of 64 bits become decimals.
                if name.startswith("u64"):
                    mine = [None if v is None else int(v) for v in mine]
                b.check("pyarrow, %s of %s as %s" % (name, s, c), str(x[name].to_pylist()), str(mine))


def shapes(b, sim):
    b.con.execute("copy (%s) to '%s/big.parquet' (format parquet, compression zstd)" % (BIG, b.tmp))
    big = "'%s/big.parquet'" % b.tmp
    b.con.execute("create table big as from %s" % big)
    want = "select count(*), sum(hash(columns(*))) from %s"
    whole = b.rows(want % "big")
    options = ["compression %s" % c for c in CODECS] + ["file_size_bytes '2MB', row_group_size 20000", "per_thread_output", "row_groups_per_file 2", "row_group_size 7000", "file_size_bytes 3000000, partition_by (flag), write_partition_columns, row_group_size 10000"]
    for i, o in enumerate(options):
        for place, disk in [(b.tmp, b.tmp)] + ([("s3://bucket", b.tmp + "/bucket")] if sim else []):
            to = "%s/big%d" % (place, i)
            err = b.ours("copy (select * from %s order by a) to '%s' (format parquet, %s)" % (big, to, o))
            b.check("big, %s, %s" % (o, place), None, err)
            if err:
                continue
            at = "%s/big%d" % (disk, i)
            files = [at] if os.path.isfile(at) else sorted(glob.glob(at + "/**/*.parquet", recursive=True), key=lambda f: (os.path.dirname(f), int(re.search(r"(\d+)\.parquet", f)[1])))
            b.check("several files, %s" % o, "compression" not in o and not o.startswith("row_group_size"), len(files) > 1)
            many = "read_parquet(%s, hive_partitioning = false)" % files
            b.check("rows of big, %s, %s" % (o, place), whole, b.rows(want % many))
            if "partition" not in o:
                b.check("order of big, %s, %s" % (o, place), [("true",)], b.rows("select bool_and(a = i) from (select a, row_number() over () - 1 as i from %s)" % many))
            for w in ["a between 1000 and 2000", "s = 'text 77'", "steps is null and l < 5000", "r > 0.999", "rough < '01'", "smooth = 'abab' and a > 400000"]:
                b.check("%s in big, %s" % (w, o), b.rows(want % ("big where " + w)), b.rows(want % ("%s where %s" % (many, w))))


def little(b, sim):
    """With so little memory that the rows wait on disk and are read back in pieces."""
    big, temp = "'%s/big.parquet'" % b.tmp, b.tmp + "/temp"
    # The last column only needs more than 64 bits far into the rows.
    b.con.execute("create table wide as select *, a::hugeint * a * a * a as w from big")
    whole = b.rows("select count(*), sum(hash(columns(*)::varchar)) from wide")
    options = ["compression snappy", "compression zstd, row_group_size 7000", "file_size_bytes '2MB', row_group_size 20000", "per_thread_output", "partition_by (flag), write_partition_columns", "partition_by (steps), write_partition_columns, row_groups_per_file 1"]
    for i, o in enumerate(options):
        for place, disk in [(b.tmp, b.tmp)] + ([("s3://bucket", b.tmp + "/bucket")] if sim else []):
            for order in ["", " order by a"]:
                name = "/little%d%s" % (i, order.replace(" ", "_"))
                err = b.ours("copy (select *, a::hugeint * a * a * a as w from %s%s) to '%s' (format parquet, %s)" % (big, order, place + name, o), "--memory", "8", "--temp", temp)
                b.check("little memory, %s%s, %s" % (o, order, place), None, err)
                if err:
                    continue
                at = disk + name
                files = [at] if os.path.isfile(at) else sorted(glob.glob(at + "/**/*.parquet", recursive=True), key=lambda f: (os.path.dirname(f), int(re.search(r"(\d+)\.parquet", f)[1])))
                many = "read_parquet(%s, hive_partitioning = false)" % files
                b.check("rows with little memory, %s%s, %s" % (o, order, place), whole, b.rows("select count(*), sum(hash(columns(*)::varchar)) from " + many))
                if order:
                    b.check("order with little memory, %s, %s" % (o, place), [("true",)], b.rows("select bool_and(a > coalesce(before, -1)) from (select a, lag(a) over (partition by %s order by file_index, file_row_number) as before from read_parquet(%s, hive_partitioning = false, file_row_number = true))" % ("file_index" if "partition" in o else "1", files)))
                b.check("nothing else is left there", [], [f for f in glob.glob(at + "*/**", recursive=True, include_hidden=True) + glob.glob(os.path.dirname(at) + "/.little*") if os.path.isfile(f) and not f.endswith(".parquet") and f != at])
    b.check("no temporary files are left", [], glob.glob(temp + "/**/*", recursive=True) and [f for f in glob.glob(temp + "/**/*", recursive=True) if os.path.isfile(f)])


def runs(b, sim):
    b.con.execute("copy (%s) to '%s/small.parquet'" % (SMALL, b.tmp))
    t = "'%s/small.parquet'" % b.tmp
    b.con.execute("create table small as from %s" % t)
    for i, run in enumerate(RUNS):
        for place, disk in [(b.tmp, b.tmp)] + ([("s3://bucket", b.tmp + "/bucket")] if sim else []):
            x, y = "%s/x%d%s" % (b.tmp, i, "" if place == disk else "-s3"), "%s/y%d" % (disk, i)
            os.makedirs(x, exist_ok=True)
            os.makedirs(y, exist_ok=True)
            for q in run:
                try:
                    b.con.execute(q.format(t="small", d=x))
                    err = None
                except duckdb.Error as e:
                    err = str(e)
                # COPY takes a table's name or a query, and a file is neither.
                mine = re.sub(r"^copy \{t\} \((.*?)\) to", r"copy (select \1 from {t}) to", q).replace("copy {t} to", "copy (from {t}) to")
                got = b.ours(mine.format(t=t, d="%s/y%d" % (place, i)))
                b.check("whether it works: %s" % q, err is None, got is None)
            names = [sorted(UUID.sub("UUID", os.path.relpath(f, d)) for f in glob.glob(d + "/**", recursive=True, include_hidden=True) if os.path.isfile(f)) for d in (x, y)]
            b.check("files of %s" % run, *names)
            if names[0] == names[1] and names[0]:
                # Two layouts in one directory can't both be columns.
                hive = "false" if len({"/".join(re.findall("[^/=]+(?==)", n)) for n in names[0]}) > 1 else "true"
                tell = "select * from read_parquet('%s/**', union_by_name = true, hive_partitioning = " + hive + ")"
                b.check("rows of %s" % run, b.rows(tell % x), b.rows(tell % y))
                # Numbers written in a query are BIGINT here, and names in it without quotes are in small letters.
                if "{t}" not in run[0]:
                    continue
                b.check("types of %s" % run, *[b.con.execute("select column_name, column_type from (describe from read_parquet('%s/**', union_by_name = true, hive_partitioning = %s))" % (d, hive)).fetchall() for d in (x, y)])


def main():
    binary = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory() as tmp:
        root = tmp + "/files"
        data.make(root)
        os.makedirs(tmp + "/bucket")
        b = Bench(binary, tmp)
        sim = None
        if len(sys.argv) > 2:
            import remote
            sim = remote.Sim(os.path.abspath(sys.argv[2]), tmp)
            os.environ.update(AWS_ENDPOINT_URL="http://127.0.0.1:%d" % sim.port, AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="y", AWS_REGION="us-east-1", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
        try:
            types(b, root)
            runs(b, sim)
            shapes(b, sim)
            little(b, sim)
        finally:
            if sim:
                sim.p.terminate()
        print("%d of %d checks passed" % (b.done - b.bad, b.done))
    sys.exit(b.bad > 0)


if __name__ == "__main__":
    main()
