"""installed.py DRIVER [ICEBLOOD]: queries with a released ADBC driver alone, then with ICEBLOOD, an engine in a process of its own.
DRIVER is its path, or the name adbc_driver_iceblood once a Linux package has installed it. Needs adbc_driver_manager and pyarrow."""
import sys
import tempfile

import adbc_driver_manager.dbapi as adbc


def check(driver, **more):
    with tempfile.TemporaryDirectory() as folder:
        options = {"adbc.iceblood.folder": folder, "adbc.iceblood.init": "none", **more}
        with adbc.connect(driver=driver, db_kwargs=options, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("create table made (n int)")
            cur.execute("insert into made values (40), (2)")
            cur.execute("select sum(n) as n from made where n > ?", [0])
            assert cur.fetchall() == [(42,)]
            info = conn.adbc_get_info()
            print(info["driver_name"], info["driver_version"], "with", info["vendor_name"], info["vendor_version"])


check(sys.argv[1])
for engine in sys.argv[2:]:
    check(sys.argv[1], **{"adbc.iceblood.engine": engine})
