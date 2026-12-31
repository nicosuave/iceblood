"""What a statement answers with."""

import collections
import uuid

import pyarrow as pa

from .display import table_text
from .errors import InterfaceError
from .python_values import values_of

SHOWN_ROWS = 20


class Result:
    """The rows of a statement. They come from the engine as they are read, once each: `fetchone`, `fetchmany`, `fetchall` and iteration
    give the next rows as tuples, and the other methods all that are left."""

    def __init__(self, connection, rows=None, types=(), schema=None):
        self._connection = connection
        self._batches = collections.deque()
        # Whether the engine has more.
        self._open = schema is not None
        self._error = None
        self._taken = False
        self._tuples = iter(())
        self._tuple_batch = None
        self._tuple_offset = 0
        self._types = list(types)
        self._schema = schema if schema is not None else pa.schema([])
        self._rows = rows

    @property
    def schema(self):
        """The Arrow schema."""
        return self._schema

    @property
    def columns(self):
        return self._schema.names

    @property
    def types(self):
        """The SQL types of the columns."""
        return list(self._types)

    @property
    def description(self):
        """As PEP 249 has it, or None for a statement without a result."""
        if not self._types:
            return None
        return [(n, t, None, None, None, None, None) for n, t in zip(self.columns, self._types)]

    @property
    def rowcount(self):
        """The rows of the whole result, or -1 without one."""
        return -1 if self._rows is None else self._rows

    def _next_batch(self):
        with self._connection._turn:
            if self._batches:
                return self._batches.popleft()
            if self._error:
                raise self._error
            return self._connection._read(self) if self._open else None

    def _remaining(self):
        """Batches up to the end."""
        while (batch := self._next_batch()) is not None:
            yield batch

    def _take(self):
        if self._taken:
            raise InterfaceError("the result was read already: run the statement again, or keep what the first call returned")
        self._taken = True
        if self._tuple_batch is not None and self._tuple_offset < self._tuple_batch.num_rows:
            self._batches.appendleft(self._tuple_batch.slice(self._tuple_offset))
        self._tuple_batch = None
        self._tuples = iter(())

    # ---- Whole results ----

    def arrow(self):
        """A pyarrow.Table."""
        self._take()
        return pa.Table.from_batches(self._remaining(), self._schema)

    def fetch_record_batch(self):
        """A pyarrow.RecordBatchReader, for results larger than memory."""
        self._take()
        return pa.RecordBatchReader.from_batches(self._schema, self._remaining())

    def __arrow_c_stream__(self, requested_schema=None):
        return self.fetch_record_batch().__arrow_c_stream__(requested_schema)

    def df(self, **options):
        """A pandas.DataFrame. DECIMAL and HUGEINT become float64, as in DuckDB. `options` are those of pyarrow.Table.to_pandas."""
        table = self.arrow()
        for i, field in enumerate(table.schema):
            if pa.types.is_decimal(field.type):
                table = table.set_column(i, field.name, table.column(i).cast(pa.float64()))
        return table.to_pandas(**{"date_as_object": False, **options})

    def pl(self):
        """A polars.DataFrame."""
        import polars

        return polars.from_arrow(self.arrow())

    # ---- Tuples ----

    def _rows_of(self, batch):
        columns = []
        for values, kind in zip(batch.columns, self._types):
            found = values_of(values)
            if kind == "UUID":
                found = [v if v is None else uuid.UUID(bytes=v) for v in found]
            elif kind == "UHUGEINT":
                found = [v if v is None else int(v) for v in found]
            elif pa.types.is_decimal(values.type) and not kind.startswith("DECIMAL"):
                # Arrow has no integers of 128 bits.
                found = [v if v is None else int(v) for v in found]
            columns.append(found)
        return zip(*columns)

    def __iter__(self):
        return self

    def __next__(self):
        if self._taken:
            raise StopIteration
        while True:
            for row in self._tuples:
                self._tuple_offset += 1
                return row
            self._tuple_batch = self._next_batch()
            if self._tuple_batch is None:
                raise StopIteration
            self._tuple_offset = 0
            self._tuples = self._rows_of(self._tuple_batch)

    def fetchone(self):
        return next(self, None)

    def fetchmany(self, size=1):
        return [row for _, row in zip(range(size), self)]

    def fetchall(self):
        return list(self)

    # ---- Display ----

    def __repr__(self):
        """The next rows, which stay to be read."""
        if not self._types or self.columns == ["Success"] and self._rows == 0:
            return "<iceblood.Result without rows>"
        if self._taken:
            return f"<iceblood.Result of {self._rows} rows, read already>"
        with self._connection._turn:
            while self._open and sum(b.num_rows for b in self._batches) < SHOWN_ROWS:
                if (batch := self._connection._read(self)) is not None:
                    self._batches.append(batch)
            first = pa.Table.from_batches(self._batches, self._schema).slice(0, SHOWN_ROWS)
        rows = [row for b in first.to_batches() for row in self._rows_of(b)]
        return table_text(self.columns, self._types, rows, self._rows)
