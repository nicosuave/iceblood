"""The engines that a file can run on: a session of iceblood over a directory of Iceberg tables, or DuckDB itself, which checks the runner."""

import os
import pathlib
import re
import sys
import threading
import warnings

import texts

ROOT = pathlib.Path(__file__).resolve().parents[2]


class Failed(Exception):
    """An error that the engine answered with."""

    def __init__(self, message, state=None):
        super().__init__(message)
        self.state = state


class Crashed(Exception):
    pass


class InternalLeak(Crashed):
    """An internal NUL-prefixed token leaked into query output, column names, types, or error messages."""


class Hung(Exception):
    pass


# Synthetic names prefixed with \0 in pkg/engine, pkg/sql, and pkg/scan.
INTERNAL_TOKEN = re.compile(
    r"(?:\x00|\\0|\\u0000)(?:"
    r"function|past|at|external|deletes|made(?:_rows|\d+)?|changed_rows|name|file|"
    r"given|place|accept_keys|with|ready|is_value|on\d+_\d+|which|rows|into|"
    r"csv|start|fault|json|show|out|over|item|variable|#\d+"
    r")(?![a-z_])"
)
# Queries or files that intentionally construct or read NUL bytes in user data (including AFL/fuzz binary CSV inputs).
NUL_INPUT = re.compile(
    r"\x00|\\x00|\\0|chr\s*\(\s*0\s*\)|char\s*\(\s*0\s*\)|null_?byte|nul_field|null_terminator"
    r"|decode\s*\(|from_hex\s*\(|unhex\s*\(|[/\\]afl[/\\]|fuzz",
    re.I,
)


def _leak_in(text, allow_raw_nul=False):
    if text is None:
        return None
    if m := INTERNAL_TOKEN.search(text):
        return text[max(0, m.start() - 20) : m.end() + 40]
    if not allow_raw_nul and "\x00" in text:
        at = text.index("\x00")
        return text[max(0, at - 20) : at + 40]
    return None


class Iceblood:
    """`iceblood pipe`, with a directory of its own for the tables. Other connections are other processes on that directory."""

    def __init__(self, binary, folder, memory, workers, timeout, in_memory=False):
        os.environ["ICEBLOOD_BINARY"] = str(binary)
        sys.path.insert(0, str(ROOT / "python" / "src"))
        import iceblood

        self.errors = iceblood
        self.timeout = timeout
        folder.mkdir(parents=True, exist_ok=True)
        temp = folder.parent / "spill"
        temp.mkdir(exist_ok=True)
        self.connection = iceblood.connect(folder=None if in_memory else folder, init=False, memory=memory, workers=workers, temp=temp)
        self.zone = None
        self.in_memory = in_memory
        self._has_nul_input = False
        if in_memory:
            self.run("ATTACH ':memory:' AS memory")
            self.run("USE memory")

    def run(self, sql):
        """(types, columns of texts) or None for a statement without a result."""
        # The database of a directory of tables is called iceberg, and that of DuckDB's tests memory.
        if not self.in_memory:
            sql = re.sub(r"\bmemory\.(?=main\.[\w\"])", "", sql)
        if not self._has_nul_input and NUL_INPUT.search(sql):
            self._has_nul_input = True
        engine = self.connection._engine
        late = []

        def end():
            late.append(True)
            engine._process.kill()

        timer = threading.Timer(self.timeout, end)
        timer.start()
        try:
            result = self.connection.execute(sql)
            types = result.types
            table = result.arrow() if types else None
        except self.errors.Error as e:
            if late:
                raise Hung(f"no answer in {self.timeout} s") from e
            if self.connection.closed:
                raise Crashed(str(e)) from e
            if hit := _leak_in(str(e), allow_raw_nul=self._has_nul_input):
                raise InternalLeak(f"internal token leak in error: {hit!r} ({str(e)[:400]!r})") from e
            raise Failed(str(e), e.sqlstate) from e
        finally:
            timer.cancel()
        if re.match(r"\s*(set|reset|pragma|call)\b.*time[_\s]*zone", sql, re.I | re.S):
            self.zone = None
        for name in result.columns:
            if hit := _leak_in(name, allow_raw_nul=self._has_nul_input):
                raise InternalLeak(f"internal token leak in column name: {hit!r}")
        if not types:
            return None
        for kind in types:
            if hit := _leak_in(kind, allow_raw_nul=self._has_nul_input):
                raise InternalLeak(f"internal token leak in type: {hit!r}")
        columns = self._columns(table, types)
        for col_name, col in zip(result.columns, columns):
            for cell in col:
                if hit := _leak_in(cell, allow_raw_nul=self._has_nul_input):
                    raise InternalLeak(f"internal token leak in column {col_name!r}: {hit!r}")
        return types, columns

    def _columns(self, table, types):
        if self.zone is None and texts.zoned(types):
            name = self.connection.execute("SELECT current_setting('timezone')").fetchall()[0][0]
            self.zone = texts.zone_named(name)
        return [texts.column(table.column(i), texts.kind_of(t), self.zone) for i, t in enumerate(types)]

    def close(self):
        self.connection.close()


class DuckDB:
    def __init__(self, folder, timeout):
        import duckdb

        self.duckdb = duckdb
        self.timeout = timeout
        self.connection = duckdb.connect(str(folder) + ".db" if folder else ":memory:", config={"allow_unsigned_extensions": "true"})
        self.connection.execute("SET arrow_lossless_conversion=true; SET TimeZone='UTC'")

    def run(self, sql):
        late = []
        timer = threading.Timer(self.timeout, lambda: (late.append(True), self.connection.interrupt()))
        timer.start()
        try:
            self.connection.execute(sql)
            if self.connection.description is None:
                return None
            types = [str(d[1]) for d in self.connection.description]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                table = self.connection.to_arrow_table()
        except (self.duckdb.Error, RuntimeError, ValueError) as e:
            if late:
                raise Hung(f"no answer in {self.timeout} s") from e
            raise Failed(str(e)) from e
        finally:
            timer.cancel()
        zone = None
        if texts.zoned(types):
            zone = texts.zone_named(self.connection.execute("SELECT current_setting('timezone')").fetchall()[0][0])
        return types, [texts.column(table.column(i), texts.kind_of(t), zone) for i, t in enumerate(types)]

    def another(self):
        """Another connection to the same database."""
        other = object.__new__(DuckDB)
        other.duckdb, other.timeout, other.connection = self.duckdb, self.timeout, self.connection.cursor()
        other.connection.execute("SET arrow_lossless_conversion=true; SET TimeZone='UTC'")
        return other

    def close(self):
        self.connection.close()
