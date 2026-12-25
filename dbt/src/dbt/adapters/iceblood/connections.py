import threading
from contextlib import contextmanager
from multiprocessing.context import SpawnContext
from typing import Any, Optional

import iceblood
from dbt.adapters.contracts.connection import AdapterRequiredConfig, AdapterResponse, Connection, ConnectionState
from dbt.adapters.events.logging import AdapterLogger
from dbt.adapters.exceptions import FailedToConnectError
from dbt.adapters.sql import SQLConnectionManager
from dbt_common.exceptions import DbtDatabaseError, DbtRuntimeError

from .embedded import Pool
from .script import split
from .server import ServerConnection

logger = AdapterLogger("Iceblood")


class IcebloodConnectionManager(SQLConnectionManager):
    TYPE = "iceblood"

    def __init__(self, profile: AdapterRequiredConfig, mp_context: SpawnContext):
        super().__init__(profile, mp_context)
        self._pool = Pool(profile.credentials, profile.threads)
        self._statement = threading.local()

    # ---- Connections ----

    def open(self, connection: Connection) -> Connection:  # type: ignore[override]
        if connection.state == ConnectionState.OPEN:
            return connection
        c = self.profile.credentials
        try:
            connection.handle = ServerConnection(c.url, c.token, c.ca_file, c.retry_seconds) if c.url else self._pool.take()
        except (iceblood.Error, OSError) as e:
            connection.handle = None
            connection.state = ConnectionState.FAIL
            raise FailedToConnectError(str(e)) from e
        connection.state = ConnectionState.OPEN
        return connection

    def cleanup_all(self) -> None:
        super().cleanup_all()
        self._pool.close()

    def cancel(self, connection: Connection) -> None:
        try:
            connection.handle.interrupt()
        except (iceblood.Error, OSError) as e:
            logger.debug(f"Can't cancel the query of {connection.name}: {e}")

    @contextmanager
    def exception_handler(self, sql: str):
        try:
            yield
        except iceblood.Error as e:
            logger.debug(f"iceblood error {e.sqlstate}: {e}")
            self.rollback_if_open()
            raise DbtDatabaseError(str(e).strip()) from e
        except DbtRuntimeError:
            self.rollback_if_open()
            raise
        except Exception as e:
            self.rollback_if_open()
            raise DbtRuntimeError(str(e)) from e

    # ---- Statements ----

    def add_query(self, sql: str, auto_begin: bool = True, *args, **kwargs):
        """Each statement commits by itself, unless a materialization has called `adapter.begin_transaction()`. dbt would otherwise begin
        one before most statements, and in Iceberg views, schemas and DROP aren't part of transactions."""
        statements = split(sql)
        self._statement.verb = statements[-1].verb if statements else ""
        return super().add_query(sql, False, *args, **kwargs)

    def get_response(self, cursor: Any) -> AdapterResponse:  # type: ignore[override]
        verb = getattr(self._statement, "verb", "")
        rows: Optional[int] = cursor.rowcount if cursor.rowcount >= 0 else None
        return AdapterResponse(_message=verb or "OK" if rows is None else f"{verb} {rows}".strip(), code=verb, rows_affected=rows)

    def commit(self) -> Optional[Connection]:  # type: ignore[override]
        """dbt's own materializations commit whether or not anything has begun."""
        connection = self.get_thread_connection()
        if not connection.transaction_open:
            return connection
        # A failed COMMIT ends the transaction, so there is nothing to roll back.
        connection.transaction_open = False
        self.add_commit_query()
        return connection

    def clear_transaction(self) -> None:
        self.rollback_if_open()

    @classmethod
    def data_type_code_to_name(cls, type_code: Any) -> str:
        return str(type_code)
