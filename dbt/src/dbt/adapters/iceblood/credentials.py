"""The profile: which engine to talk to, and how to set up its session."""

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from dbt.adapters.contracts.connection import Credentials
from dbt_common.dataclass_schema import dbtClassMixin
from dbt_common.exceptions import DbtRuntimeError

# What the engine calls the tables of a folder.
FOLDER_DATABASE = "iceberg"
OPTION = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
EMBEDDED_ONLY = ("folder", "init", "attach", "secrets", "settings", "workers", "memory", "cache_memory", "disk_cache", "disk_cache_size", "temp")


def quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def literal(value: Any) -> str:
    """`value` as SQL."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return "MAP {" + ", ".join(f"{literal(str(k))}: {literal(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(map(literal, value)) + "]"
    return "'" + str(value).replace("'", "''") + "'"


def options_sql(options: Dict[str, Any]) -> str:
    """The parenthesized options of ATTACH and CREATE SECRET."""
    for name in options:
        if not OPTION.fullmatch(name):
            raise DbtRuntimeError(f"{name!r} isn't the name of an option")
    return "(" + ", ".join(f"{name} {literal(value)}" for name, value in options.items() if value is not None) + ")"


@dataclass
class Attachment(dbtClassMixin):
    """A catalog: ATTACH 'path' AS alias (options)."""

    path: str
    alias: str
    options: Dict[str, Any] = field(default_factory=dict)

    def sql(self) -> str:
        options = self.options if any(name.lower() == "type" for name in self.options) else {"type": "iceberg", **self.options}
        return f"ATTACH {literal(self.path)} AS {quoted(self.alias)} {options_sql(options)}"


@dataclass
class IcebloodCredentials(Credentials):
    database: str = ""
    schema: str = ""

    # An engine of its own
    folder: Optional[str] = None
    init: Optional[str] = None
    attach: List[Attachment] = field(default_factory=list)
    secrets: List[Dict[str, Any]] = field(default_factory=list)
    settings: Dict[str, Any] = field(default_factory=dict)
    workers: Optional[int] = None
    memory: Optional[int] = None
    cache_memory: Optional[int] = None
    disk_cache: Optional[str] = None
    disk_cache_size: Optional[int] = None
    temp: Optional[str] = None

    # A server
    url: Optional[str] = None
    token: Optional[str] = None
    ca_file: Optional[str] = None
    retry_seconds: int = 300

    _ALIASES = {"catalog": "database"}

    def __post_init__(self):
        if not self.schema:
            raise DbtRuntimeError("the profile needs a `schema`")
        ways = [name for name in ("folder", "init", "attach", "url") if getattr(self, name)]
        if len(ways) > 1 and ways != ["init", "attach"]:
            raise DbtRuntimeError(f"the profile has {' and '.join(f'`{w}`' for w in ways)}, which exclude each other")
        if self.url:
            if wrong := [name for name in EMBEDDED_ONLY if getattr(self, name)]:
                raise DbtRuntimeError(f"`{wrong[0]}` is for an embedded engine. With `url` it is set on the server")
        elif self.token or self.ca_file:
            raise DbtRuntimeError("`token` and `ca_file` belong to a server's `url`")
        if self.folder:
            if self.database not in ("", FOLDER_DATABASE):
                raise DbtRuntimeError(f"the database of a `folder` is always {FOLDER_DATABASE}, not {self.database}")
            self.database = FOLDER_DATABASE
        elif not self.database and self.attach:
            self.database = self.attach[0].alias
        if not self.database:
            raise DbtRuntimeError("the profile needs a `database`: the name of the attached catalog that dbt builds in")
        for name in ("folder", "init", "disk_cache", "temp", "ca_file"):
            if (path := getattr(self, name)) and "://" not in path:
                setattr(self, name, os.path.expanduser(path))

    @property
    def type(self) -> str:
        return "iceblood"

    @property
    def unique_field(self) -> str:
        return self.url or self.folder or (self.attach[0].path if self.attach else self.init) or self.database

    def _connection_keys(self) -> Tuple[str, ...]:
        """What `dbt debug` shows. `attach`, `secrets` and `token` can hold keys."""
        return ("database", "schema", "url", "folder", "init", "workers", "memory", "disk_cache", "temp")

    def session_sql(self) -> List[str]:
        """What a new engine runs first. Never logged, since it can hold keys."""
        statements = []
        for secret in self.secrets:
            options = dict(secret)
            name = options.pop("name", None)
            statements.append(f"CREATE SECRET {quoted(name) + ' ' if name else ''}{options_sql(options)}")
        statements += [a.sql() for a in self.attach]
        for name, value in self.settings.items():
            if not OPTION.fullmatch(name):
                raise DbtRuntimeError(f"{name!r} isn't the name of a setting")
            statements.append(f"SET {name} = {literal(value)}")
        if not self.folder:
            statements.append(f"USE {quoted(self.database)}")
        return statements
