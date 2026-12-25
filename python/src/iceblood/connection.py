"""Connections: a session with the engine, in a process of its own."""

import contextlib
import os
import pathlib
import shutil
import tempfile
import threading
import weakref

import pyarrow as pa
import pyarrow.parquet

from . import values
from .cursor import Cursor
from .engine import Engine
from .errors import Error, InterfaceError, from_engine
from .result import Result


def _quoted(text, mark):
    return mark + text.replace(mark, mark * 2) + mark


def _reader(data):
    """Whatever has rows, as a RecordBatchReader."""
    if isinstance(data, pa.RecordBatchReader):
        return data
    if isinstance(data, pa.RecordBatch):
        data = pa.Table.from_batches([data])
    elif type(data).__module__.partition(".")[0] == "pandas":
        data = pa.Table.from_pandas(data, preserve_index=False)
    elif isinstance(data, dict):
        data = pa.table(data)
    if isinstance(data, pa.Table):
        return data.to_reader()
    if hasattr(data, "__arrow_c_stream__"):
        return pa.RecordBatchReader.from_stream(data)
    raise InterfaceError(f"{type(data).__name__} has no rows that Arrow can read")


class Connection:
    """A session: attached catalogs, `USE`, settings, temporary tables and an open transaction are its own. It runs one statement at a time,
    and threads that share it take turns."""

    def __init__(self, options=(), env=None):
        self._engine = Engine(options, env)
        self._turn = threading.RLock()
        self._number = 0
        # The request whose rows the engine is sending, and a weak reference to who reads them.
        self._sending = None
        # Where `register` writes, and what removes it.
        self._folder = None
        self._clean = lambda: None
        self._registered = {}
        self._in_transaction = False
        self._owner = os.getpid()
        self._end = weakref.finalize(self, Engine.close, self._engine)

    # ---- Statements ----

    def execute(self, sql, parameters=()):
        """Runs `sql`, one or several statements with semicolons between them, and returns the Result of the last one.
        `parameters` are the values of `?` or `$1`, `$2` in it."""
        sent = values.encode(parameters)
        with self._turn:
            self._check()
            self._settle()
            self._number += 1
            number = self._number
            return self._engine.exchange(number, lambda: self._begin(number), lambda: self._engine.ask(number, sql, sent))

    sql = execute

    def executemany(self, sql, rows):
        """Runs `sql` once for each of `rows`. Each INSERT outside a transaction is a commit: `register` the rows and INSERT ... SELECT instead."""
        result = Result(self)
        for row in rows:
            result = self.execute(sql, row)
        return result

    def _begin(self, number):
        """Reads the start of a reply."""
        head = self._engine.read_json()
        self._in_transaction = head["transaction"]
        if "error" in head:
            raise from_engine(head["error"])
        if "types" not in head:
            return Result(self)
        schema = self._engine.read_frame()
        if schema is None:
            raise self._finish() or InterfaceError("the engine sent no schema")
        result = Result(self, head["rows"], head["types"], pa.ipc.read_schema(schema))
        self._sending = (number, weakref.ref(result))
        return result

    def _finish(self):
        """Reads the end of a reply, after its last row. Returns what kept the engine from sending the others, if anything."""
        self._sending = None
        last = self._engine.read_json()
        return from_engine(last["error"]) if "error" in last else None

    def _read(self, result):
        """The next batch of `result` from the engine, or None after the last. The caller has `_turn`."""
        self._check()
        return self._engine.exchange(self._sending[0], lambda: self._batch(result))

    def _batch(self, result):
        try:
            frame = self._engine.read_frame()
            if frame is not None:
                return pa.ipc.read_record_batch(frame, result._schema)
            error = self._finish()
        except Error as e:
            result._error, result._open = e, False
            raise
        result._open = False
        if error:
            result._error = error
            raise error
        return None

    def _settle(self):
        """Makes way for the next statement: keeps the rest of the result that is being read, or cancels it if nobody can read it any more."""
        if self._sending is None:
            return
        number, reader = self._sending
        result = reader()
        if result is None:
            self._engine.exchange(number, self._drain, lambda: self._engine.stop(number))
            return
        try:
            while (batch := self._engine.exchange(number, lambda: self._batch(result))) is not None:
                result._batches.append(batch)
        except Error:
            # Whoever reads `result` gets it.
            self._check()

    def _drain(self):
        while self._engine.read_frame() is not None:
            pass
        self._finish()

    def interrupt(self):
        """Cancels the running statement, from another thread. It raises InterruptedError."""
        self._engine.stop(self._number)

    # ---- Transactions ----

    @property
    def in_transaction(self):
        return self._in_transaction

    def begin(self):
        self.execute("BEGIN")
        return self

    def commit(self):
        """Commits the open transaction, if there is one. Outside of one each statement commits by itself."""
        if self._in_transaction:
            self.execute("COMMIT")

    def rollback(self):
        if self._in_transaction:
            self.execute("ROLLBACK")

    @contextlib.contextmanager
    def transaction(self):
        """`with connection.transaction():` commits at the end, and rolls back after an exception."""
        self.begin()
        try:
            yield self
        except BaseException:
            if self._engine.usable:
                self.rollback()
            raise
        self.commit()

    # ---- Rows from Python ----

    def register(self, name, data):
        """Makes `data` a temporary view: a pyarrow Table or reader, a pandas or Polars DataFrame, a dict of columns, or anything else with
        an Arrow stream. It is written to a temporary Parquet file, so later changes of `data` aren't seen."""
        with self._turn:
            self._check()
            if self._folder is None:
                self._folder = tempfile.mkdtemp(prefix="iceblood-python-")
                self._clean = weakref.finalize(self, _remove, self._folder, os.getpid())
            self._number += 1
            path = pathlib.Path(self._folder, f"{self._number}.parquet")
            with _reader(data) as reader, pyarrow.parquet.ParquetWriter(path, reader.schema, compression="lz4") as writer:
                for batch in reader:
                    writer.write_batch(batch)
            self.execute(f"CREATE OR REPLACE TEMP VIEW {_quoted(name, chr(34))} AS SELECT * FROM read_parquet({_quoted(path.as_posix(), chr(39))})")
            self._forget(name)
            self._registered[name] = path
        return self

    def unregister(self, name):
        with self._turn:
            self.execute(f"DROP VIEW IF EXISTS {_quoted(name, chr(34))}")
            self._forget(name)
        return self

    def _forget(self, name):
        if path := self._registered.pop(name, None):
            with contextlib.suppress(OSError):
                path.unlink()

    # ---- The connection ----

    def cursor(self):
        """A DB-API cursor of this session."""
        self._check()
        return Cursor(self)

    @property
    def version(self):
        return self._engine.version

    @property
    def closed(self):
        return not self._engine.usable

    def _check(self):
        if self._owner != os.getpid():
            raise InterfaceError("the connection belongs to the process that this one was forked from: connect again")
        if not self._engine.usable:
            raise InterfaceError("the connection is closed")

    def close(self):
        """Ends the session. An open transaction is rolled back, and results that weren't read to the end are lost."""
        self._end()
        self._clean()
        self._in_transaction = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def __repr__(self):
        return f"<iceblood.Connection, {'closed' if self.closed else self.version}>"


def _remove(folder, owner):
    if owner == os.getpid():
        shutil.rmtree(folder, ignore_errors=True)


def connect(
    folder=None,
    *,
    init=None,
    namespace=None,
    workers=None,
    memory=None,
    cache_memory=None,
    disk_cache=None,
    disk_cache_size=None,
    temp=None,
    env=None,
):
    """Starts an engine and connects to it. Without arguments it has the catalogs of `~/.iceblood/init.sql`.

    folder: a directory or object-store URL of tables, instead of a catalog
    init: another startup file, or False for none
    namespace: the namespace of unqualified names
    workers: threads
    memory, cache_memory, disk_cache_size: in MB
    disk_cache, temp: directories for the disk cache, which is off by default, and for spilled data
    env: the engine's environment variables, instead of this process's
    """
    options = ["--no-init"] if init is False else []
    given = {
        "--folder": folder,
        "--init": init or None,
        "--namespace": namespace,
        "--workers": workers,
        "--memory": memory,
        "--cache-memory": cache_memory,
        "--disk-cache": disk_cache,
        "--disk-cache-size": disk_cache_size,
        "--temp": temp,
    }
    for name, value in given.items():
        if value is not None:
            options += [name, os.fspath(value) if isinstance(value, os.PathLike) else str(value)]
    return Connection(options, env)
