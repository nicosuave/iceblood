FROM python:3.13-slim-trixie
RUN pip install --no-cache-dir duckdb==2.0.1
ADD --chmod=755 https://github.com/krallin/tini/releases/download/v0.19.0/tini-static-amd64 /tini
COPY ext/duckflight.duckdb_extension /ext/
COPY ext/avro.duckdb_extension ext/httpfs.duckdb_extension ext/iceberg.duckdb_extension /root/.duckdb/extensions/v2.0.1/linux_amd64/
COPY serve.py forward.py /
RUN mkdir /data
EXPOSE 8123
ENTRYPOINT ["/tini", "-g", "--", "python", "-u", "/serve.py"]
