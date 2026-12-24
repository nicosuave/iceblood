"""iceblood's shell on a pseudo-terminal, whose screen pyte draws."""
import fcntl, os, pty, select, signal, struct, tempfile, termios, time

import pyte


class Terminal:
    def __init__(self, binary, *args, cols=80, rows=30, home=None, env=None, cwd=None):
        self.home = home or tempfile.mkdtemp()
        self.screen = pyte.HistoryScreen(cols, rows, history=10_000)
        self.stream = pyte.ByteStream(self.screen)
        self.raw = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ.update({"HOME": self.home, "TERM": "xterm-256color", "NO_COLOR": "1", **(env or {})})
            os.chdir(cwd or ".")
            os.execv(binary, [binary, *args])
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def read(self, wait):
        """Takes in output until there is none for `wait` seconds, or for a second. False once the program has ended."""
        stop = time.time() + 1
        while time.time() < stop and select.select([self.fd], [], [], wait)[0]:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return False
            if not data:
                return False
            self.raw += data
            self.stream.feed(data)
        return True

    def send(self, keys, wait=0.05):
        os.write(self.fd, keys.encode())
        self.read(wait)

    def until(self, test, what, limit=20):
        end = time.time() + limit
        while not test():
            if time.time() > end:
                raise AssertionError(f"waited {limit} s for {what}:\n{self.text()}")
            self.read(0.02)

    def prompt(self):
        """Waits for an empty prompt."""
        self.until(lambda: self.lines()[self.screen.cursor.y].endswith(">") and self.raw.rstrip().endswith(b"\x1b[?25h"), "a prompt")

    def run(self, text):
        """Enters `text` and returns what is on the screen after it."""
        before = len(self.raw)
        self.send(text + "\r")
        self.until(lambda: b"\x1b[?2004l" in self.raw[before:], "the statement to be taken")
        after = self.raw.index(b"\x1b[?2004l", before)
        self.until(lambda: b"\x1b[?2004h" in self.raw[after:], "the statement to end")
        self.prompt()
        return self.raw[after + 8:self.raw.rindex(b"\x1b[?2004h")].decode().replace("\r\n", "\n")

    def lines(self):
        return [line.rstrip() for line in self.screen.display]

    def text(self):
        return "\n".join(self.lines()).rstrip()

    def end(self, limit=10):
        """The exit code of a program that is ending."""
        stop = time.time() + limit
        while time.time() < stop:
            self.read(0.02)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                os.close(self.fd)
                return os.waitstatus_to_exitcode(status)
        os.kill(self.pid, signal.SIGKILL)
        raise AssertionError("it didn't end:\n" + self.text())
