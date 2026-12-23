"""Lay warehouse directories out as buckets for the simulated S3 server, with s3:// paths in the metadata.

    python s3_lake.py ROOT WAREHOUSE...

Each WAREHOUSE becomes the bucket ROOT/<its name, with - for _>. Data files are hard links, so ROOT
must be on the same disk. Then serve ROOT and query s3://<bucket>:

    s3sim --latency-us 30000 --jitter-us 10000 --conn-mbps 90 --total-mbps 600 ROOT

Needs pyarrow and pyiceberg.
"""
import glob
import os
import shutil
import sys

import pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.io.pyarrow import PyArrowFileIO


def on_disk(where):
    return os.environ["LAKE_ROOT"] + "/" + where[5:] if where.startswith("s3://") else where


class LocalS3(PyArrowFileIO):
    """Reads and writes s3:// paths as files under LAKE_ROOT."""

    def new_input(self, location):
        f = super().new_input(on_disk(location))
        f._location = location
        return f

    def new_output(self, location):
        os.makedirs(os.path.dirname(on_disk(location)), exist_ok=True)
        f = super().new_output(on_disk(location))
        f._location = location
        return f

    def delete(self, location):
        return super().delete(on_disk(location))


def main():
    root, *lakes = sys.argv[1:]
    root = os.environ["LAKE_ROOT"] = os.path.abspath(root)
    for lake in lakes:
        bucket = os.path.basename(os.path.normpath(lake)).replace("_", "-")
        os.makedirs(f"{root}/{bucket}")
        catalog = SqlCatalog("x", uri=f"sqlite:///{root}/{bucket}.db", warehouse=f"s3://{bucket}", **{"py-io-impl": "s3_lake.LocalS3"})
        catalog.create_namespace("m")
        for t in sorted(os.listdir(lake)):
            files = sorted(glob.glob(f"{lake}/{t}/data/*.parquet"))
            if not files:
                continue
            home = f"{root}/{bucket}/{t}"
            os.makedirs(home + "/data")
            for f in files:
                os.link(f, f"{home}/data/{os.path.basename(f)}")
            made = catalog.create_table(f"m.{t}", pq.read_schema(files[0]).remove_metadata(), location=f"s3://{bucket}/{t}")
            made.add_files([f"s3://{bucket}/{t}/data/{os.path.basename(f)}" for f in files])
            shutil.copy(on_disk(catalog.load_table(f"m.{t}").metadata_location), f"{home}/metadata/v1.metadata.json")
            with open(f"{home}/metadata/version-hint.text", "w") as f:
                f.write("1")
        print(bucket, "ok")


if __name__ == "__main__":
    main()
