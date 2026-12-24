"""alp.py ICEBLOOD: reads alp.parquet, whose column `d` is ALP and whose `e` holds the same values plain, by way of a copy without ALP."""
import os, subprocess, sys, tempfile
import pyarrow.parquet as pq

src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alp.parquet")
with tempfile.TemporaryDirectory(prefix="iceblood-alp-") as d:
    subprocess.run([sys.argv[1], f"copy (select i, d, e from '{src}' order by i) to '{d}/out.parquet'"], check=True, capture_output=True)
    t = pq.read_table(f"{d}/out.parquet")
    got, want = (t[c].to_numpy().tobytes() for c in "de")
    ok = t["i"].to_pylist() == list(range(2000)) and got == want
print("alp:", t.num_rows, "rows,", "0 wrong" if ok else "WRONG")
sys.exit(not ok)
