import hashlib, os, subprocess, sys, time
import duckdb
token = os.environ["ICEBLOOD_TOKEN"]
os.makedirs("/data/tmp", exist_ok=True)
with open("/data/duckflight.toml", "w") as f:
    f.write(f'[tokens.bench]\nsha256 = "{hashlib.sha256(token.encode()).hexdigest()}"\nsubject = "bench"\nscopes = ["query:execute", "transaction:manage"]\n')
c = duckdb.connect("/data/bench.duckdb", config={"allow_unsigned_extensions": "true"})
for s in ["LOAD icu", "LOAD httpfs", "LOAD avro", "LOAD iceberg", "SET GLOBAL temp_directory='/data/tmp'",
          "ATTACH '' AS google (TYPE iceberg, ENDPOINT 'http://catalog.internal', AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none')",
          "LOAD '/ext/duckflight.duckdb_extension'",
          "SELECT * FROM duckflight_serve('http', '127.0.0.1:4080', config_file := '/data/duckflight.toml')"]:
    print(s[:60], c.execute(s).fetchall(), flush=True)
print(c.execute("SELECT version(), current_setting('memory_limit'), current_setting('threads'), current_setting('temp_directory')").fetchall(), flush=True)
print(c.execute("SELECT extension_name, extension_version FROM duckdb_extensions() WHERE loaded").fetchall(), flush=True)
subprocess.run([sys.executable, "-I", "/forward.py"])
