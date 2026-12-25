"""COMMENT ON for tables, columns and views in a REST catalog: PyIceberg must find a table's in its property `comment` and a column's in
the schema's `doc`, and the catalog a view's in its property `comment`.

    comments.py ICEBLOOD BUCKET     (with AWS_ENDPOINT_URL and keys set, as for the catalog in the README)
"""
import json
import os
import pathlib
import socket
import subprocess
import sys
import time
import urllib.request

from pyiceberg.catalog.rest import RestCatalog

ICE, BUCKET = sys.argv[1:3]
HERE = pathlib.Path(__file__).resolve().parent
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    PORT = s.getsockname()[1]
URI = f"http://127.0.0.1:{PORT}"


def must(sql):
    p = subprocess.run([ICE, "--no-init", "--namespace", "default", sql], capture_output=True, text=True, env={**os.environ, "ICEBERG_CATALOG_URI": URI})
    assert p.returncode == 0, (sql, p.stderr)
    return [line for line in p.stdout.splitlines()[1:] if not line.startswith("time_us")]


def view_comment():
    with urllib.request.urlopen(f"{URI}/v1/namespaces/default/views/v") as r:
        return json.load(r)["metadata"]["properties"].get("comment")


server = subprocess.Popen([sys.executable, HERE / "rest_catalog.py", str(PORT), os.environ["AWS_ENDPOINT_URL"], BUCKET])
try:
    for _ in range(600):
        assert server.poll() is None
        try:
            urllib.request.urlopen(f"{URI}/v1/config").read()
            break
        except OSError:
            time.sleep(0.1)
    must("create table t (a int, b varchar)")
    must("insert into t values (1, 'x')")
    must("create view v as select a from t")
    must("comment on table t is 'it''s \"one\"'")
    must("comment on column t.a is 'a number'")
    must("comment on view v is 'numbers'")
    table = RestCatalog("c", uri=URI).load_table("default.t")
    assert table.properties["comment"] == "it's \"one\"", table.properties
    assert [f.doc for f in table.schema().fields] == ["a number", None], table.schema()
    assert view_comment() == "numbers"
    assert must("select table_name, column_name, comment from duckdb_columns() order by all") == ["t,a,a number", "t,b,NULL", "v,a,NULL"]
    assert must("select comment from duckdb_views()") == ["numbers"]
    assert must("select * from v") == ["1"]
    for what in ("table t", "column t.a", "view v"):
        must(f"comment on {what} is null")
    table = RestCatalog("c", uri=URI).load_table("default.t")
    assert "comment" not in table.properties and [f.doc for f in table.schema().fields] == [None, None] and view_comment() is None
    print("comments: as PyIceberg and the catalog have them")
finally:
    server.terminate()
    server.wait(20)
