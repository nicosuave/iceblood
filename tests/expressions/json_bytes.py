# json_bytes.py: compressed megabytes of a JSON column, of a few of its paths as columns of their own, and of the same documents as a shredded VARIANT.
import duckdb, os, tempfile
from events import make

FILE, OUT = make(), os.path.join(tempfile.gettempdir(), 'iceblood-json-bytes.parquet')
con = duckdb.connect()
con.execute('SET threads=4')
E, C, A, S = "js->>'event' AS event", "js->'user'->>'country' AS country", "(js->>'amount')::DOUBLE AS amount", "js->>'session' AS session"
for name, columns in {'JSON text': 'js', 'one path': E, 'three paths': f'{E}, {C}, {A}', 'four paths, one a session id': f'{E}, {C}, {A}, {S}', 'shredded VARIANT': 'js::JSON::VARIANT AS v'}.items():
    con.execute(f"COPY (SELECT {columns} FROM '{FILE}') TO '{OUT}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 125000)")
    print(f'{name:30} {os.path.getsize(OUT) / 1e6:6.1f} MB')
os.remove(OUT)
