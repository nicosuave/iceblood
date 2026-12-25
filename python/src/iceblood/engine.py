"""One engine process, `iceblood pipe`, and the frames that go to it and come back. docs/pipe.md describes them."""

import json
import os
import platform
import select
import signal
import struct
import subprocess
import tempfile
import threading
import weakref

import pyarrow as pa

from . import binary
from .errors import InterfaceError, OperationalError, from_engine

PROTOCOL = 1
LENGTH = struct.Struct("<Q")
F_SETPIPE_SZ = 1031
PIPE_BYTES = 1 << 20
CLOSE_SECONDS = 5
LOOK_MS = 200
ILLEGAL_INSTRUCTION = (-4, 0xC000001D)  # what a process ends with on Linux, and on Windows

engines = weakref.WeakSet()


def _let_go():
    """A forked child has the pipes too. Left open there, they would keep the engine alive after its owner has gone."""
    for engine in list(engines):
        engine.forget()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_let_go)


class Engine:
    """Speaks the protocol, without knowing about results. Only `stop` may be called while another thread is in a call."""

    def __init__(self, options, env=None):
        # A file, since nobody would empty a pipe while the engine runs.
        self._errors = tempfile.TemporaryFile()
        # Ctrl-C reaches every process of the terminal's group. The client decides what it means for a query.
        apart = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        command = [binary.find(), "pipe", *options]
        try:
            self._process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._errors, bufsize=0, env=env, **apart
            )
        except OSError as e:
            self._errors.close()
            raise InterfaceError(f"can't start {command[0]}: {e}") from e
        self._writing = threading.Lock()
        self._owner = os.getpid()
        engines.add(self)
        self._widen()
        try:
            hello = self.read_json()
            if "error" in hello:
                raise from_engine(hello["error"])
            if hello["protocol"] != PROTOCOL:
                raise InterfaceError(f"{command[0]} is {hello['version']}, whose protocol {hello['protocol']} this package doesn't speak")
        except BaseException:
            self.close()
            raise
        self.version = hello["version"]

    def _widen(self):
        """Linux gives a pipe 64 KB, which takes a switch between the processes for each of them."""
        try:
            import fcntl

            fcntl.fcntl(self._process.stdout, F_SETPIPE_SZ, PIPE_BYTES)
        except (ImportError, OSError):
            pass

    def ask(self, number, sql, values=b""):
        self._send(json.dumps({"id": number, "sql": sql, "stop": 0}).encode(), values)

    def stop(self, number):
        """Cancels request `number`, or does nothing if it is over."""
        self._send(json.dumps({"id": 0, "sql": "", "stop": number}).encode(), b"")

    def _send(self, *frames):
        if self._process is None:
            raise InterfaceError("the connection is closed")
        data = memoryview(b"".join(part for f in frames for part in (LENGTH.pack(len(f)), f)))
        try:
            with self._writing:
                while data:
                    data = data[self._process.stdin.write(data) :]
        except OSError as e:
            raise self._died() from e

    def exchange(self, number, work, ask=None):
        """Runs `ask` and `work`, which read or write whole frames. Ctrl-C can't end them halfway through one: it cancels request
        `number`, and the KeyboardInterrupt comes once the engine has answered. The third one ends the engine."""
        before = signal.getsignal(signal.SIGINT) if threading.current_thread() is threading.main_thread() else None
        if not callable(before):
            if ask:
                ask()
            return work()
        pressed = []
        asked = ask is None

        def press(*event):
            pressed.append(event)
            if len(pressed) == 3:
                self._process.kill()
            elif asked:
                self.stop(number)

        signal.signal(signal.SIGINT, press)
        try:
            if ask:
                ask()
                asked = True
                if pressed:
                    self.stop(number)
            return work()
        finally:
            signal.signal(signal.SIGINT, before)
            if pressed:
                before(*pressed[-1])

    def read_json(self):
        return json.loads(self.read_frame().to_pybytes())

    def read_frame(self):
        """The next frame, in memory that Arrow can use as it is, or None if it is empty."""
        head = bytearray(LENGTH.size)
        self._fill(memoryview(head))
        (size,) = LENGTH.unpack(head)
        if size == 0:
            return None
        frame = pa.allocate_buffer(size)
        self._fill(memoryview(frame))
        return frame

    def _fill(self, into):
        if self._process is None:
            raise InterfaceError("the connection is closed")
        while into:
            self._wait()
            n = self._process.stdout.readinto(into)
            if not n:
                raise self._died()
            into = into[n:]

    def _wait(self):
        """Until there is something to read. A signal just before a system call doesn't interrupt that, and Python would run its
        handler only when the call returns, which for a read is at the end of the query. So this returns now and then."""
        if hasattr(select, "poll"):  # not on Windows
            poll = select.poll()
            poll.register(self._process.stdout, select.POLLIN)
            while not poll.poll(LOOK_MS):
                pass

    def _died(self):
        try:
            code = self._process.wait(CLOSE_SECONDS)
        except subprocess.TimeoutExpired:
            code = None
        said = self._said()
        if code in ILLEGAL_INSTRUCTION and platform.machine().lower() in ("x86_64", "amd64"):
            said = f"illegal instruction. The x86-64 engine needs a CPU with AVX2. {said}".strip()
        self.close()
        return OperationalError(f"the engine ended with code {code}{': ' + said if said else ''}", "08006")

    def _said(self):
        """What the engine last wrote to standard error, up to the usage that follows a wrong option."""
        self._errors.seek(max(0, self._errors.seek(0, os.SEEK_END) - 65536))
        return self._errors.read().decode(errors="replace").split("\nusage:")[0].strip().removeprefix("iceblood: ")

    @property
    def usable(self):
        return self._process is not None

    def forget(self):
        """Closes this process's ends of the pipes and leaves the engine to its owner."""
        if self._process is None:
            return
        for end in (self._process.stdin, self._process.stdout, self._errors):
            try:
                end.close()
            except OSError:
                pass
        # It isn't a child of this process, or has ended already: nobody has to wait for it.
        self._process.returncode = self._process.returncode or 0
        self._process = None

    def close(self):
        """Ends the engine, which rolls back an open transaction and removes its temporary files."""
        process = self._process
        if process is None:
            return
        if self._owner == os.getpid():
            process.stdin.close()
            process.stdout.close()
            try:
                process.wait(CLOSE_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self.forget()
