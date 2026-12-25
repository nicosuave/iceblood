"""The exceptions of the DB-API (PEP 249), by SQLSTATE."""


class Warning(Exception):
    """PEP 249 asks for it."""


class Error(Exception):
    """`sqlstate` is None for errors of the client. `line` and `column` count from 1 in the SQL, where the place is known."""

    def __init__(self, message, sqlstate=None, line=None, column=None):
        super().__init__(f"{line}:{column}: {message}" if line else message)
        self.sqlstate = sqlstate
        self.line = line
        self.column = column


class InterfaceError(Error):
    pass


class DatabaseError(Error):
    pass


class DataError(DatabaseError):
    pass


class OperationalError(DatabaseError):
    pass


class IntegrityError(DatabaseError):
    pass


class InternalError(DatabaseError):
    pass


class ProgrammingError(DatabaseError):
    pass


class NotSupportedError(DatabaseError):
    pass


class InterruptedError(OperationalError):
    """The query was cancelled."""


BY_STATE = {"57014": InterruptedError, "42P02": ProgrammingError, "08P01": ProgrammingError}
BY_CLASS = {
    "0A": NotSupportedError,
    "22": DataError,
    "23": IntegrityError,
    "3F": ProgrammingError,
    "42": ProgrammingError,
    "XX": InternalError,
}


def from_engine(error):
    """The exception for the `error` object of a reply."""
    state = error["sqlstate"]
    kind = BY_STATE.get(state) or BY_CLASS.get(state[:2], OperationalError)
    return kind(error["message"], state, error.get("line"), error.get("column"))
