#!/usr/bin/env python3
"""saves.py DIR [CHECK...]: edits notebooks in the window of the build in DIR, by keys alone, and looks at the files.

Needs a desktop: on macOS the permission to control the computer, on Linux xdotool and python-xlib.
"""
import os, re, signal, subprocess, sys, tempfile, time

DIR = os.path.abspath(sys.argv[1])
MAC = sys.platform == "darwin"
HOME = os.path.realpath(tempfile.mkdtemp())
WORK = os.path.join(HOME, "work")
os.mkdir(WORK)
TWO = "-- @orders\nSELECT 1 AS a;\n\nSELECT 2 AS b;\n"


def keys(text=None, key=None, command=False):
    if MAC:
        what = 'keystroke "%s"' % (text or key) if key != "Return" and key != "End" else "key code %d" % {"Return": 36, "End": 119}[key]
        subprocess.run(["osascript", "-e", 'tell application "System Events" to %s%s' % (what, " using command down" if command else "")], check=True)
    elif text:
        subprocess.run(["xdotool", "type", "--delay", "60", text], check=True, stderr=subprocess.DEVNULL)
    else:
        subprocess.run(["xdotool", "key", ("ctrl+" if command else "") + key], check=True, stderr=subprocess.DEVNULL)


class Window:
    """The notebook with the file at `path`, or without one."""

    def __init__(self, path=None):
        args = [DIR + "/iceblood", "notebook", "--no-init", "--folder", HOME] + ([path] if path else [])
        self.run = subprocess.Popen(args, cwd=WORK, env=dict(os.environ, HOME=HOME))
        time.sleep(5 if MAC else 3)
        if not MAC:
            self.id = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "."], capture_output=True, text=True).stdout.split()[-1]
            subprocess.run(["xdotool", "windowsize", self.id, "1280", "860", "windowfocus", self.id], stderr=subprocess.DEVNULL)
            time.sleep(1)

    def edit(self, text):
        """Types at the end of the first line of the picked cell."""
        keys(key="Return")
        keys(key="End")
        keys(text)

    def close(self):
        if MAC:
            keys(key="q", command=True)
        else:
            from Xlib import X, display, protocol
            d = display.Display()
            w = d.create_resource_object("window", int(self.id))
            data = (32, [d.intern_atom("WM_DELETE_WINDOW"), X.CurrentTime, 0, 0, 0])
            w.send_event(protocol.event.ClientMessage(window=w, client_type=d.intern_atom("WM_PROTOCOLS"), data=data))
            d.flush()
        self.run.wait(10)

    def kill(self):
        for pid in subprocess.run(["pgrep", "-P", str(self.run.pid)], capture_output=True, text=True).stdout.split() + [self.run.pid]:
            try: os.kill(int(pid), signal.SIGKILL)
            except ProcessLookupError: pass
        self.run.wait()
        time.sleep(1)


def write(name, text):
    path = os.path.join(WORK, name)
    with open(path, "w") as f: f.write(text)
    return path


def read(path):
    with open(path) as f: return f.read()


def versions(path):
    """Kinds and texts of the versions of a file, the oldest first."""
    at = HOME + "/.iceblood/history" + os.path.realpath(path)
    names = sorted(os.listdir(at)) if os.path.isdir(at) else []
    return [(re.fullmatch(r"\d+-(\w+)\.sql", n)[1], read(os.path.join(at, n))) for n in names]


def same(got, want, what):
    if got != want: raise SystemExit("%s:\n got %r\nwant %r" % (what, got, want))


def wait_for(path, part, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if os.path.exists(path) and part in read(path): return
        time.sleep(0.05)
    raise SystemExit("%s doesn't have %r but %r" % (path, part, read(path) if os.path.exists(path) else None))


def check_typing():
    """Typing is saved in few writes, a window that isn't used writes nothing, and closing saves the rest."""
    path = write("typing.sql", TWO)
    was = os.stat(path).st_ino
    w = Window(path)
    same((os.stat(path).st_ino, versions(path)), (was, []), "an unused window wrote")
    states = {was}
    reader = subprocess.Popen([sys.executable, "-c", """
import os, sys, time
seen, end = [], time.time() + 9
while time.time() < end:
    try: st = os.stat(sys.argv[1])
    except FileNotFoundError: raise SystemExit("the file was gone for a moment")
    if (st.st_ino, st.st_mtime_ns) not in seen: seen.append((st.st_ino, st.st_mtime_ns))
    time.sleep(0.01)
print(len(seen) - 1)""", path], stdout=subprocess.PIPE, text=True)
    w.edit(", 1 AS " + "x" * 60)
    wait_for(path, "x" * 60)
    writes = int(reader.communicate()[0])
    if not 1 <= writes <= 4: raise SystemExit("67 keys made %d writes" % writes)
    keys(", 3 AS last")
    w.close()
    edited = TWO.replace("AS a", "AS a, 1 AS " + "x" * 60 + ", 3 AS last")
    same(read(path), edited, "the file after closing")
    same(versions(path), [("found", TWO), ("edited", edited)], "the versions of one burst")
    same([n for n in os.listdir(WORK) if n.startswith(".") or n.endswith(".tmp")], [], "what is left beside the notebook")


def check_unnamed():
    """A notebook without a file gets one, and one that nothing was written in doesn't."""
    w = Window()
    w.close()
    same([n for n in os.listdir(WORK) if n.startswith("Untitled")], [], "files of an empty notebook")
    w = Window()
    keys("SELECT 42 AS n")
    w.close()
    same(read(os.path.join(WORK, "Untitled.sql")), "SELECT 42 AS n;\n", "the new file")


def check_outside():
    """What another program writes is shown, and never lost to an edit."""
    path = write("outside.sql", TWO)
    w = Window(path)
    other = "SELECT 5 AS five;\n"
    write("outside.sql", other)
    time.sleep(4)
    same([k for k, _ in versions(path)], ["found", "outside"], "the versions after a change outside")
    w.edit(", 6 AS six")
    wait_for(path, "SELECT 5 AS five, 6 AS six;")
    # Both change at once: the file stays as the other program wrote it until a side is taken.
    keys(", 7 AS mine")
    write("outside.sql", "SELECT 8 AS theirs;\n")
    time.sleep(4)
    same(read(path), "SELECT 8 AS theirs;\n", "the file that both changed")
    w.kill()
    same([(k, t) for k, t in versions(path)][-2:], [("edited", "SELECT 5 AS five, 6 AS six, 7 AS mine;\n"), ("outside", "SELECT 8 AS theirs;\n")], "the versions of both sides")


def check_crash():
    """A window that is killed while it saves leaves a whole file."""
    path = write("crash.sql", TWO)
    for i in range(6):
        w = Window(path)
        before = read(path)
        w.edit(", %d AS c" % i)
        end = time.time() + 4
        time.sleep(0.9)
        while read(path) == before and time.time() < end: pass
        w.kill()
        if not re.fullmatch(r"-- @orders\nSELECT 1 AS a(, \d AS c)*;\n\nSELECT 2 AS b;\n", read(path)): raise SystemExit("broken: %r" % read(path))


def check_half():
    """Half a string can't be saved. The file keeps what it had, and gets the rest once the string is whole."""
    path = write("half.sql", TWO)
    w = Window(path)
    w.edit(", 'half")
    time.sleep(6)
    same(read(path), TWO, "the file with half a string")
    keys(" and whole' AS s")
    wait_for(path, "'half and whole' AS s")
    w.close()


if __name__ == "__main__":
    checks = {n[6:]: f for n, f in globals().items() if n.startswith("check_")}
    for name in sys.argv[2:] or checks:
        checks[name]()
        print("ok", name, flush=True)
