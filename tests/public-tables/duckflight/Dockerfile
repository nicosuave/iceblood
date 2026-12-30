FROM python:3.13-slim-trixie
RUN pip install --no-cache-dir duckdb==2.0.1
ADD --chmod=755 https://github.com/krallin/tini/releases/download/v0.19.0/tini-static-amd64 /tini
ADD --checksum=sha256:8b32bf5b3580195b2e1aa82d0b5158874fd90d8f7b774a954654e3bea68069dd \
    https://github.com/sidequery/duckflight-extension/releases/download/v0.2.8/duckflight-linux_amd64.duckdb_extension /ext/duckflight.duckdb_extension
RUN python -c "import duckdb; duckdb.execute('INSTALL avro; INSTALL httpfs; INSTALL iceberg')"
COPY serve.py forward.py /
RUN mkdir /data
EXPOSE 8123
ENTRYPOINT ["/tini", "-g", "--", "python", "-u", "/serve.py"]
