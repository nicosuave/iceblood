"""SQL over Apache Iceberg tables and Parquet files.

    import iceblood

    iceblood.sql("SELECT * FROM 'events.parquet' LIMIT 10")       # shows the rows at a prompt
    iceblood.sql("SELECT count(*) FROM shop.orders").df()          # catalogs of ~/.iceblood/init.sql

    with iceblood.connect("s3://bucket/warehouse") as conn:        # a folder of tables, without a catalog
        table = conn.sql("SELECT * FROM shop.orders WHERE id > ?", [100]).arrow()
"""

import os
import threading

from .connection import Connection, connect
from .cursor import Cursor
from .errors import (
    DatabaseError,
    DataError,
    Error,
    IntegrityError,
    InterfaceError,
    InternalError,
    InterruptedError,
    NotSupportedError,
    OperationalError,
    ProgrammingError,
    Warning,
)
from .result import Result

apilevel = "2.0"
threadsafety = 2
paramstyle = "qmark"

_shared = None
_shared_owner = None
_making = threading.Lock()


def default_connection():
    """The connection of `iceblood.sql`, made when it is first needed, and again after it was closed or this process was forked."""
    global _shared, _shared_owner
    with _making:
        if _shared is None or _shared.closed or _shared_owner != os.getpid():
            _shared, _shared_owner = connect(), os.getpid()
        return _shared


def execute(sql, parameters=()):
    """Runs `sql` on the default connection and returns its Result."""
    return default_connection().execute(sql, parameters)


sql = execute

__all__ = [
    "Connection",
    "Cursor",
    "DataError",
    "DatabaseError",
    "Error",
    "IntegrityError",
    "InterfaceError",
    "InternalError",
    "InterruptedError",
    "NotSupportedError",
    "OperationalError",
    "ProgrammingError",
    "Result",
    "Warning",
    "connect",
    "default_connection",
    "execute",
    "sql",
]
