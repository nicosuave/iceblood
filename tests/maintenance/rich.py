"""Variant and geometry columns keep their values through compaction. rich.py ICEBLOOD"""
import os, subprocess, sys, tempfile

BIN = os.path.abspath(sys.argv[1])
ROOT = tempfile.mkdtemp(prefix="iceblood-rich-")


def ice(q):
    r = subprocess.run([BIN, "--warehouse", ROOT, q], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"FAILED {q}\n{r.stderr}{r.stdout}")
    return r.stdout


ice("create table t (a int, v variant, g geometry) with ('format-version' = 3)")
for i in range(6):
    ice(f"insert into t select {i}, {{'k': {i}, 's': 'x{i}'}}::variant, 'POINT({i} 1)'::geometry")
# One that has none of the others' fields.
ice("insert into t select 9, 'text'::variant, null")
ice("delete from t where a = 3")
q = "select a, v, v.k, st_astext(g) from t order by a"
before = ice(q)
for options in ("", ", strategy => 'sort', sort_order => 'a desc'"):
    made = ice(f"call rewrite_data_files('t', options => map('rewrite-all', 'true'){options})")
    assert ",1," in made, made
    assert ice(q) == before
print("variants and geometries are as they were")
