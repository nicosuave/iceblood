"""Queries of TPC-H and TPC-DS with the parameter that depends on the scale factor, for the scripts here."""
import re

# DuckDB's text has Q11's threshold for scale factor 1.
AT_ONE = "0.0001000000"


def queries(con, scale, suite="tpch"):
    """DuckDB's queries by number, for data of this scale factor: TPC-H 2.4.11.3 has Q11's FRACTION as 0.0001 / SF. `con` has loaded the suite."""
    out = dict(con.execute(f"select query_nr, query from {suite}_queries() order by 1").fetchall())
    if suite == "tpch":
        assert out[11].count(AT_ONE) == 1, "Q11's text has changed"
        out[11] = out[11].replace(AT_ONE, f"{0.0001 / scale:.12f}")
    return out


def scale_of(con, schema=""):
    """The scale factor of TPC-H's tables in `con`: 10,000 suppliers each."""
    return con.execute(f"select count(*) from {schema}supplier").fetchone()[0] / 10_000


def scale_in(lake):
    """The scale factor in a folder's name, such as lake/tpch-sf10-plain."""
    found = re.search(r"sf(\d+(?:\.\d+)?)", lake)
    if not found:
        raise SystemExit(f"{lake}: no scale factor in the name, as in tpch-sf10-plain")
    return float(found[1])
