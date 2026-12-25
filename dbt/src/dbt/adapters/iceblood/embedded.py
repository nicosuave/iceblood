"""Engines that belong to this dbt process, one for each thread that needs one."""

import os
import re
import threading
from typing import List

import iceblood

from .credentials import IcebloodCredentials

UNITS = {"MiB": 1, "GiB": 1024, "TiB": 1024 * 1024}
# The engine's own defaults are 80% of the machine's memory, and 25% for the data cache.
CACHE_SHARE = 25 / 80


def memory_limit() -> int:
    """In MB, what an engine on this machine takes as its limit."""
    with iceblood.connect(init=False) as engine:
        ((text,),) = engine.execute("SELECT value FROM duckdb_settings() WHERE name = 'memory_limit'").fetchall()
    number, unit = re.fullmatch(r"([\d.]+) (\w+)", text).groups()
    return int(float(number) * UNITS[unit])


class Pool:
    """dbt opens and closes a connection for each node. Starting an engine takes a while and loses its cache, so they are kept."""

    def __init__(self, credentials: IcebloodCredentials, threads: int):
        self._credentials = credentials
        self._threads = max(threads, 1)
        self._lock = threading.Lock()
        self._idle: List[iceblood.Connection] = []
        self._limits = None

    def take(self) -> "PooledConnection":
        with self._lock:
            engine = self._idle.pop() if self._idle else None
            if engine is None and self._limits is None:
                self._limits = self._shares()
        return PooledConnection(self, engine or self._start())

    def _shares(self) -> dict:
        """The memory of the profile, or else of the machine, divided among the threads."""
        c = self._credentials
        memory, cache = c.memory, c.cache_memory
        if self._threads > 1 and memory is None:
            memory = memory_limit()
        if cache is None and memory is not None:
            cache = int(memory * CACHE_SHARE)
        return {"memory": memory and max(memory // self._threads, 1), "cache_memory": cache and max(cache // self._threads, 1)}

    def _start(self) -> iceblood.Connection:
        c = self._credentials
        if c.folder and "://" not in c.folder:
            # The engine lists only a folder that is there.
            os.makedirs(c.folder, exist_ok=True)
        engine = iceblood.connect(
            c.folder,
            init=c.init or False,
            workers=c.workers,
            disk_cache=c.disk_cache,
            disk_cache_size=c.disk_cache_size,
            temp=c.temp,
            **self._limits,
        )
        try:
            for statement in c.session_sql():
                engine.execute(statement)
        except BaseException:
            engine.close()
            raise
        return engine

    def give_back(self, engine: iceblood.Connection) -> None:
        with self._lock:
            self._idle.append(engine)

    def close(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for engine in idle:
            engine.close()


class PooledConnection:
    def __init__(self, pool: Pool, engine: iceblood.Connection):
        self._pool = pool
        self._engine = engine

    @property
    def version(self) -> str:
        return self._engine.version

    def cursor(self) -> "EmbeddedCursor":
        return EmbeddedCursor(self._engine)

    def interrupt(self) -> None:
        self._engine.interrupt()

    def rollback(self) -> None:
        if not self._engine.closed:
            self._engine.rollback()

    def close(self) -> None:
        if not self._engine.closed:
            self._engine.rollback()
            self._pool.give_back(self._engine)


class EmbeddedCursor(iceblood.Cursor):
    def execute(self, sql, bindings=None):
        super().execute(sql, bindings or ())
        if self._result.columns == ["Success"]:
            self.rowcount = -1
        return self
