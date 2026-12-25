"""The DB-API's cursor (PEP 249), for libraries that expect one."""

import re

from .errors import InterfaceError
from .result import Result

CHANGES = re.compile(r"\b(insert|update|delete|merge|copy|create|truncate)\b", re.IGNORECASE)


class Cursor:
    arraysize = 1

    def __init__(self, connection):
        self.connection = connection
        self.rowcount = -1
        self._result = None

    def execute(self, sql, parameters=()):
        self._result = result = self.connection.execute(sql, parameters)
        self.rowcount = result.rowcount
        if result.columns == ["Count"] and result.rowcount == 1 and CHANGES.search(sql):
            # What a statement that changes a table answers with is no row to fetch here.
            self.rowcount = result.fetchone()[0]
            self._result = Result(self.connection)
        return self

    def executemany(self, sql, rows):
        changed = 0
        for row in rows:
            self.execute(sql, row)
            changed += max(self.rowcount, 0)
        self.rowcount = changed
        return self

    @property
    def result(self):
        """The Result of the last statement."""
        if self._result is None:
            raise InterfaceError("no statement was executed")
        return self._result

    @property
    def description(self):
        return self._result.description if self._result else None

    def fetchone(self):
        return self.result.fetchone()

    def fetchmany(self, size=None):
        return self.result.fetchmany(self.arraysize if size is None else size)

    def fetchall(self):
        return self.result.fetchall()

    def __iter__(self):
        return iter(self.result)

    def setinputsizes(self, sizes):
        pass

    def setoutputsize(self, size, column=None):
        pass

    def close(self):
        self._result = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
