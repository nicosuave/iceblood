"""A connection to `iceblood serve`. docs/protocol.md describes the requests."""

import http.client
import io
import json
import secrets
import socket
import ssl
import time
from typing import Any, List, Optional, Sequence
from urllib.parse import urlsplit

import iceblood
import pyarrow as pa
from iceblood.errors import from_engine

from .script import split

CONNECT_SECONDS = 10
# The server closes connections that were idle for two minutes. A statement sent into one can't be repeated safely.
IDLE_SECONDS = 60
BUSY = "53300"
STREAM = "application/vnd.apache.arrow.stream"
CHANGES = ("INSERT", "UPDATE", "DELETE", "MERGE", "COPY", "TRUNCATE", "CREATE TABLE")


class ServerConnection:
    """One statement at a time, except for `interrupt`."""

    def __init__(self, url: str, token: Optional[str] = None, ca_file: Optional[str] = None, retry_seconds: float = 300):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise iceblood.InterfaceError("`url` has to be http://host:port or https://host:port")
        self._address = (parts.hostname, parts.port or (443 if parts.scheme == "https" else 8123))
        self._path = parts.path.rstrip("/") + "/v1"
        self._tls = ssl.create_default_context(cafile=ca_file) if parts.scheme == "https" else None
        self._token = token
        self._retry_seconds = retry_seconds
        self._http: Optional[http.client.HTTPConnection] = None
        self._used = 0.0
        self._transaction: Optional[str] = None
        self._running: Optional[str] = None
        about = self._json("GET", "/server")
        self.version = about["version"]
        self.closed = False

    # ---- Requests ----

    def _dial(self) -> http.client.HTTPConnection:
        if self._tls:
            made: http.client.HTTPConnection = http.client.HTTPSConnection(*self._address, timeout=CONNECT_SECONDS, context=self._tls)
        else:
            made = http.client.HTTPConnection(*self._address, timeout=CONNECT_SECONDS)
        made.connect()
        # A query takes as long as it takes. Keepalive finds out about a server that is gone.
        made.sock.settimeout(None)
        made.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        return made

    def _headers(self, more=()) -> dict:
        headers = dict(more)
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if self._transaction:
            headers["Iceblood-Transaction"] = self._transaction
        return headers

    def _once(self, method: str, path: str, body: bytes, headers: dict):
        """Sends a request and reads the whole answer."""
        if self._http and time.monotonic() - self._used > IDLE_SECONDS:
            self._hang_up()
        try:
            if self._http is None:
                self._http = self._dial()
            self._http.request(method, self._path + path, body, headers)
            answer = self._http.getresponse()
            data = answer.read()
        except (OSError, http.client.HTTPException) as e:
            self._hang_up()
            host, port = self._address
            raise iceblood.OperationalError(f"no answer from {host}:{port}: {e or type(e).__name__}", "08006") from e
        self._used = time.monotonic()
        if answer.will_close:
            self._hang_up()
        return answer, data

    def _ask(self, method: str, path: str, body: bytes = b"", more=()):
        """Repeats a request as long as the server is too busy to start it."""
        until = time.monotonic() + self._retry_seconds
        while True:
            answer, data = self._once(method, path, body, self._headers(more))
            if answer.status < 400:
                return answer, data
            try:
                error = from_engine(json.loads(data)["error"])
            except (ValueError, KeyError):
                error = iceblood.OperationalError(f"the server answered with status {answer.status}", "08P01")
            wait = float(answer.getheader("Retry-After") or 1)
            if error.sqlstate != BUSY or time.monotonic() + wait > until:
                raise error
            time.sleep(wait)

    def _json(self, method: str, path: str) -> dict:
        return json.loads(self._ask(method, path)[1])

    def _hang_up(self) -> None:
        if self._http:
            self._http.close()
        self._http = None

    # ---- Statements ----

    def cursor(self) -> "ServerCursor":
        return ServerCursor(self)

    def query(self, sql: str, bindings: Sequence[Any] = ()):
        """The rows as a pyarrow.Table."""
        body = sql.encode()
        self._running = secrets.token_hex(16)
        headers = {"Accept": f'{STREAM}; codecs="lz4, zstd"', "Iceblood-Query-Id": self._running}
        if bindings:
            headers["Iceblood-Sql-Length"] = str(len(body))
            out = io.BytesIO()
            row = pa.RecordBatch.from_arrays([pa.array([v]) for v in bindings], [f"p{i}" for i in range(len(bindings))])
            with pa.ipc.new_stream(out, row.schema) as writer:
                writer.write_batch(row)
            body += out.getvalue()
        try:
            _, data = self._ask("POST", "/query", body, headers.items())
        finally:
            self._running = None
        with pa.ipc.open_stream(data) as reader:
            return reader.read_all()

    def interrupt(self) -> None:
        """Cancels the running statement, from another thread."""
        if running := self._running:
            other = self._dial()
            try:
                other.request("DELETE", f"{self._path}/query/{running}", headers=self._headers())
                other.getresponse().read()
            finally:
                other.close()

    # ---- Transactions ----

    @property
    def in_transaction(self) -> bool:
        return self._transaction is not None

    def begin(self) -> None:
        if self._transaction:
            raise iceblood.ProgrammingError("cannot start a transaction within a transaction", "25001")
        self._transaction = self._json("POST", "/transaction")["id"]

    def commit(self) -> None:
        """Without a transaction there is nothing to do, as each statement has committed."""
        if not self._transaction:
            return
        try:
            self._ask("POST", "/transaction/commit")
        finally:
            # A failed commit ends the transaction too.
            self._transaction = None

    def rollback(self) -> None:
        if self._transaction:
            try:
                self._ask("POST", "/transaction/rollback")
            finally:
                self._transaction = None

    def close(self) -> None:
        self.closed = True
        try:
            self.rollback()
        except iceblood.Error:
            pass  # The server ends it after a while.
        self._hang_up()


class ServerCursor:
    """As much of a DB-API cursor as dbt uses."""

    def __init__(self, connection: ServerConnection):
        self._connection = connection
        self._table: Optional[pa.Table] = None
        self._rows: List[tuple] = []
        self.rowcount = -1

    def execute(self, sql: str, bindings: Optional[Sequence[Any]] = None) -> "ServerCursor":
        for statement in split(sql):
            self._table, self._rows, self.rowcount = None, [], -1
            if statement.verb == "BEGIN":
                self._connection.begin()
            elif statement.verb == "COMMIT":
                if not self._connection.in_transaction:
                    raise iceblood.ProgrammingError("cannot commit - no transaction is active", "25P01")
                self._connection.commit()
            elif statement.verb == "ROLLBACK":
                self._connection.rollback()
            else:
                self._run(statement, bindings or ())
        return self

    def _run(self, statement, bindings) -> None:
        table = self._connection.query(statement.sql, bindings)
        if statement.verb in CHANGES and table.column_names == ["Count"] and table.num_rows == 1:
            self.rowcount = table.column(0)[0].as_py()
            return
        if table.column_names == ["Success"]:
            return
        self._table = table
        self.rowcount = table.num_rows
        self._rows = list(zip(*(column.to_pylist() for column in table.columns)))

    @property
    def description(self):
        if self._table is None:
            return None
        return [(f.name, str(f.type), None, None, None, None, None) for f in self._table.schema]

    def fetchone(self) -> Optional[tuple]:
        return self._rows.pop(0) if self._rows else None

    def fetchmany(self, size: int = 1) -> List[tuple]:
        taken, self._rows = self._rows[:size], self._rows[size:]
        return taken

    def fetchall(self) -> List[tuple]:
        taken, self._rows = self._rows, []
        return taken

    def close(self) -> None:
        self._table, self._rows = None, []
