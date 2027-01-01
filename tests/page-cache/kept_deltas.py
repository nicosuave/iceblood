#!/usr/bin/env python3
"""Integers of delta-encoded, uncompressed Parquet pages, which the page cache keeps as plain values of 4 or 8 bytes.

    kept_deltas.py ICEBLOOD [SEED] [QUERIES]

Writes files whose pages have values around the ends of 32 and 64 bits, nulls in no, some or all pages, and both page versions, then
runs random filters, sums and groupings four times each in one server. Every run has to give DuckDB's answer.
"""
import datetime, decimal, pathlib, random, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
import duckdb, pyarrow as pa, pyarrow.parquet as pq

ROWS = 60_000


def column(r, kind, nulls):
    """Values in stretches of one magnitude, so that pages of 4 and of 8 bytes lie next to each other."""
    low, high = {"int": (-2**31, 2**31 - 1), "uint": (0, 2**32 - 1)}.get(kind, (-2**62, 2**62))
    out = []
    while len(out) < ROWS:
        size = r.choice([5, 1000, 2**24, 2**31, 2**32, 2**45])
        base = r.choice([0, 0, -2**31, 2**31 - 1, 2**31, 2**40])
        gaps = nulls and r.random() < 0.5
        for _ in range(r.choice([1000, 5000, 9000])):
            v = min(max(base + r.randint(-size, size), low), high)
            out.append(None if gaps and r.random() < 0.1 else v)
    return out[:ROWS]


def table(r):
    t = {"n": pa.array(range(ROWS), pa.int64())}
    for name, kind, ty in [("a", "long", pa.int64()), ("b", "long", pa.int64()), ("c", "int", pa.int32()), ("u", "uint", pa.uint32())]:
        t[name] = pa.array(column(r, kind, name != "a"), ty)
    t["t"] = pa.array([v if v is None else v % 2**50 for v in column(r, "long", True)], pa.timestamp("us"))
    t["d"] = pa.array([v if v is None else decimal.Decimal(v % 10**12).scaleb(-2) for v in column(r, "long", True)], pa.decimal128(15, 2))
    return pa.table(t, schema=pa.schema([pa.field(k, v.type, nullable=k not in ("n", "a")) for k, v in t.items()]))


def query(r, sample):
    def literal(c):
        v = r.choice(sample[c])
        return "0" if v is None and c not in "td" else "timestamp '1990-01-01'" if v is None and c == "t" else "1.5" if v is None else \
            f"timestamp '{v}'" if c == "t" else str(v)
    def test():
        c = r.choice("abcutd")
        k = r.random()
        if k < 0.1: return f"{c} is {r.choice(['', 'not '])}null"
        if k < 0.3: return f"n % {r.choice([3, 50, 900])} = 1"
        if k < 0.5: return f"{c} in ({', '.join(literal(c) for _ in range(5))})"
        return f"{c} {r.choice(['<', '<=', '>', '>=', '<>'])} {literal(c)}"
    where = f" {r.choice(['and', 'or'])} ".join(test() for _ in range(r.randint(1, 3)))
    what = ", ".join(r.choice([f"sum({c}::decimal(38, 2))", f"min({c})", f"max({c})", f"count({c})"]) if c != "t" else "max(t)" for c in r.sample("abcutd", 3))
    if r.random() < 0.3: return f"select a % 7 as g, {what} from read_parquet('FILE') where {where} group by 1 order by 1"
    return f"select count(*), {what} from read_parquet('FILE') where {where}"


def ask(port, sql):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/query", sql.encode(), timeout=120) as r:
        return [tuple(x.values()) if isinstance(x, dict) else x for x in zip(*[c.to_pylist() for c in pa.ipc.open_stream(r.read()).read_all().columns])]


def plain(rows):
    return [tuple(v.replace(tzinfo=None) if isinstance(v, datetime.datetime) else None if v is None else decimal.Decimal(v) for v in r) for r in rows]


def main():
    binary, seed, count = sys.argv[1], int((sys.argv[2:] + ["1"])[0]), int((sys.argv[3:] + ["60"])[0])
    r = random.Random(seed)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    bad = 0
    with tempfile.TemporaryDirectory() as temp:
        files = []
        for version in ("1.0", "2.0"):
            t = table(r)
            path = pathlib.Path(temp, f"v{version[0]}.parquet")
            pq.write_table(t, path, compression="none", use_dictionary=False, column_encoding={c: "DELTA_BINARY_PACKED" for c in "nabcutd"},
                           data_page_version=version, data_page_size=r.choice([8192, 40_000]), row_group_size=20_000, write_page_index=r.random() < 0.5,
                           store_decimal_as_integer=True)
            files.append((path, {c: r.sample(t[c].to_pylist(), 50) for c in "abcutd"}))
        server = subprocess.Popen([binary, "serve", "--listen", f"127.0.0.1:{port}", "--folder", temp, "--temp", temp, "--allow-paths"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try: ask(port, "select 1 as x"); break
                except (urllib.error.URLError, ConnectionError): time.sleep(0.1)
            for _ in range(count):
                path, sample = r.choice(files)
                sql = query(r, sample).replace('FILE', str(path))
                want = plain(duckdb.sql(sql).fetchall())
                for run in range(4):
                    try: got = plain(ask(port, sql))
                    except urllib.error.HTTPError as e: got = e.read().decode(errors="replace")[:300]
                    if got != want:
                        bad += 1
                        print("BAD run", run + 1, sql, "\n  ", str(got)[:300], "\n  ", str(want)[:300])
                        break
        finally:
            server.terminate()
            server.wait()
    print(f"{count} queries, {bad} wrong")
    sys.exit(bad > 0)


main()
