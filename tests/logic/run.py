#!/usr/bin/env python3
"""Runs sqllogictest files on iceblood and sorts every record into a class. README.md describes the classes.

run.py ICEBLOOD FILE_OR_DIRECTORY.. [--root DIR] [--out results.jsonl] ..
"""

import argparse
import collections
import gzip
import json
import multiprocessing
import os
import pathlib
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import uuid

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import compare  # noqa: E402
import engines  # noqa: E402
import loosened  # noqa: E402
import rules  # noqa: E402
import script  # noqa: E402
import texts  # noqa: E402

# From best to worst. A record that runs several times, in a loop, counts once, for its worst.
CLASSES = {
    "passed": "the expected result, or an error where one is expected",
    "skipped": "not run: a require that isn't met, skipif, mode skip",
    "limitation": "the runner can't do it",
    "unsupported": "refused with an error for something iceblood doesn't have on purpose",
    "blocked": "failed on something that an earlier failed statement should have made",
    "order": "the expected rows in another order",
    "error": "an error where a result is expected",
    "accepted": "no error where one is expected",
    "wrong": "another result than expected",
    "hung": "no answer in time",
    "crashed": "the engine ended",
}
RANK = {name: i for i, name in enumerate(CLASSES)}
BAD = ("error", "accepted", "wrong", "hung", "crashed")

PRESENT = {
    "parquet", "json", "icu", "core_functions", "notmusl", "notmingw", "notwindows", "linux", "longdouble", "64bit", "noforcestorage",
    "no_force_storage", "nothreadsan", "strinline", "ram", "disk_space", "skip_reload", "no_alternative_verify", "no_latest_storage",
    "no_vector_verification", "allow_unsigned_extensions", "no_extension_autoloading",
}  # fmt: skip
EXACT = {"vector_size": lambda n: n <= 2048, "exact_vector_size": lambda n: n == 2048, "block_size": lambda n: n == 262144}

NAME = r'(?:(?:"[^"]+"|\w+)\s*\.\s*)*("[^"]+"|\w+)'
MADE = re.compile(
    r"\b(?:(?:create|alter|drop)\s+(?:or\s+replace\s+)?(?:(?:temp|temporary|local|global|unique|persistent|recursive|materialized)\s+)*"
    r"(?:table|view|macro|function|type|sequence|index|schema|trigger|secret)|insert\s+(?:or\s+\w+\s+)?into|update|delete\s+from|merge\s+into|"
    r"truncate(?:\s+table)?|prepare|copy|set\s+variable|attach\b.*?\bas)\s+(?:if\s+(?:not\s+)?exists\s+)?" + NAME,
    re.I | re.S,
)
# Options that count for all connections.
SHARED = re.compile(r"\s*set\s+(?:global\s+)?(immediate_transaction_mode|default_null_order)\b", re.I)
KEPT_ORDER = re.compile(r"\s*set\s+(?:global\s+|session\s+)?preserve_insertion_order\s*(?:=|to)\s*'?(\w+)", re.I)
# A query that ends in a LIMIT, and what comes before it.
LIMITED = re.compile(r"(\s*(?:select|from|with)\b.*?)\s+limit\s+\d+(?:\s+offset\s+\d+)?\s*;?\s*$", re.I | re.S)
WHOLE = re.compile(r"\s*(?:create|drop)\b", re.I)
# Files that name DuckDB's first database, or attach others, run in a database of that name, unless they need a second connection
# or start again, which only tables in a directory outlast.
IN_MEMORY = re.compile(r"\battach\b.*':memory:'|\bmemory\.|'memory'|\b(?:use|detach)\s+memory\b", re.I)
ON_DISK = re.compile(r"^(?:load|restart|concurrentloop|concurrentforeach|connection)\b|^(?:statement (?:ok|error|maybe)|query \w+(?: (?:nosort|rowsort|valuesort))?) \w", re.M)
FILES = re.compile(r"'([^']*[/.][^']*)'")


def words_of(sql):
    return set(re.findall(r"\w+", sql.lower()))


class Skipped(Exception):
    """The rest of the file isn't run."""


class Stopped(Exception):
    """`continue` in a loop."""


class FileRun:
    def __init__(self, path, options):
        self.path = pathlib.Path(path)
        self.options = options
        self.name = str(self.path.relative_to(options.root)) if self.path.is_relative_to(options.root) else str(self.path)
        self.sqlite = options.dialect == "sqlite"
        self.place = pathlib.Path(tempfile.mkdtemp(prefix="logic-", dir=options.scratch))
        (self.place / "files").mkdir()
        flat = re.sub(r"[^\w-]", "_", self.name)
        files = str(self.place / "files")
        self.names = {
            "TEST_DIR": files, "TEMP_DIR": files, "TEMP_DIR_ABSOLUTE": files, "LOCAL_TEMP_DIR": files, "TEMP_DIR_ROOT": files,
            "TEST_NAME": self.name, "TEST_NAME__NO_SLASH": self.name.replace("/", "_"), "TEST_ID": flat, "TEST_UUID": str(uuid.uuid4()),
            "WORKING_DIR": str(options.root), "WORKING_DIRECTORY": str(options.root), "DATA_DIR": f"{options.root}/data",
            "LOCAL_DATA_DIR": f"{options.root}/data", "BUILD_DIR": f"{options.root}/build", "BUILD_DIRECTORY": f"{options.root}/build",
            "CATALOG_DIR": files + "/catalog",
        }  # fmt: skip
        self.found = {}
        self.sessions = {}
        self.shared = {}
        self.database = "0"
        self.databases = {"": "0"}
        self.labels = {}
        # Whether the test turned preserve_insertion_order off.
        self.unordered = False
        self.threshold = 0
        self.loops = []
        self.skipping = 0
        # What an earlier failure left missing or different, and whether that is everything.
        self.broken = set()
        self.all_broken = ""
        # The tables made without the constraints that they should have.
        self.loose = set()

    # ---- Sessions ----

    def session(self, name=""):
        if name not in self.sessions:
            folder = self.place / f"db{self.database}"
            o = self.options
            if o.engine == "duckdb":
                first = self.sessions.get("")
                self.sessions[name] = first.another() if first else engines.DuckDB(folder, o.timeout)
            else:
                text = self.path.read_text(encoding="utf-8", errors="replace")
                in_memory = not self.sqlite and bool(IN_MEMORY.search(text)) and not ON_DISK.search(text)
                self.sessions[name] = engines.Iceblood(o.binary, folder, o.memory, o.engine_workers, o.timeout, in_memory)
                for sql in self.shared.values():
                    self.sessions[name].run(sql)
        return self.sessions[name]

    def close(self):
        for session in reversed(list(self.sessions.values())):
            session.close()
        self.unordered = False
        self.sessions = {}
        self.shared = {}

    # ---- Texts ----

    def replaced(self, text):
        for name, value in reversed(self.loops):
            names, values = [name], [value]
            if "," in name:
                names, values = name.split(","), value.split(",")
            for n, v in zip(names, values):
                text = text.replace("${" + n + "}", v).replace("{" + n + "}", v)
        for name, value in self.names.items():
            if name in text:
                text = text.replace("${" + name + "}", value).replace("{" + name + "}", value).replace(f"__{name}__", value)
        return text

    # ---- Results ----

    def note(self, record, result, sql="", why=""):
        old = self.found.get(record.line)
        if old is None or RANK[result] > RANK[old["class"]]:
            self.found[record.line] = {
                "file": self.name, "line": record.line, "class": result, "kind": " ".join([record.kind, *record.words[:1]]), "sql": sql[:4000],
                "why": why[:2000],
            }  # fmt: skip

    def breaks(self, sql):
        """The statement didn't do to its table or file what it should have."""
        self.broken |= {m.strip('"').lower() for m in MADE.findall(sql)}
        if re.match(r"\s*copy\b", sql, re.I):
            self.broken |= {f.rsplit("/", 1)[-1].lower() for f in FILES.findall(sql)}

    def mends(self, sql):
        if self.broken and WHOLE.match(sql):
            self.broken -= {m.strip('"').lower() for m in MADE.findall(sql)}

    def cause(self, sql):
        """What earlier failure this statement depends on."""
        if self.all_broken:
            return self.all_broken
        if not self.broken:
            return ""
        lower = sql.lower()
        known = words_of(sql)
        for name in self.broken:
            if name in known or not name.isidentifier() and name in lower:
                return f"{name} is not what it should be since an earlier failure"
        return ""

    def refused(self, sql, why, state):
        return rules.refused(sql, why, state) if self.options.engine == "iceblood" else None

    def loosen(self, sql, connection):
        """Makes the table of `sql` without its constraints, after iceblood refused these. True if that worked."""
        plain = loosened.loosened(sql) if self.options.engine == "iceblood" and not self.sqlite else None
        if plain is None:
            return False
        try:
            self.session(connection).run(plain)
        except (engines.Failed, texts.Unwritten):
            return False
        self.loose |= {m.strip('"').lower() for m in MADE.findall(sql)}
        self.mends(sql)
        return True

    def lacks(self, record, result, sql):
        """Whether a constraint that a table was made without can be what makes the difference."""
        if not self.loose or result not in ("accepted", "wrong", "error"):
            return False
        if result == "accepted":
            if re.match(r"\s*commit\b", sql, re.I):
                # What was to be rolled back is there now.
                self.broken |= self.loose
                return True
            said = "\n".join(record.expected)
            return bool(loosened.SAID.search(said)) if said else bool(self.loose & words_of(sql))
        return bool(loosened.SHOWN.search(sql))

    def failed(self, record, result, sql, why, state=None):
        """Notes a failure, unless it follows from an earlier one or is a refusal that we know of."""
        reason = self.refused(sql, why, state) if result in ("error", "accepted", "wrong", "order") else None
        cause = self.cause(sql)
        if result in ("crashed", "hung"):
            pass
        elif reason:
            result, why = reason[0], f"{reason[1]}: {why}"
        elif cause:
            result, why = "blocked", f"{cause}: {why}"
        elif self.lacks(record, result, sql):
            result, why = "unsupported", f"{rules.CONSTRAINT}: {why}"
        self.note(record, result, sql, why)
        if option := rules.MEANING.match(sql):
            self.all_broken = self.all_broken or f"the option {option[1].lower()} isn't set"
        if result != "order":
            self.breaks(sql)

    # ---- Records ----

    def met(self, record):
        """Whether skipif and onlyif let it run."""
        for skip, name, mark, value in record.conditions:
            if mark is None:
                holds = name in self.options.system
            else:
                here = dict(self.loops).get(name)
                if here is None:
                    here = next(v for n, v in self.loops if n.lower() == name)
                if mark in ("=", "<>"):
                    holds = (here.lower() == value) == (mark == "=")
                else:
                    a, b = int(here), int(value)
                    holds = {"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[mark]
            if holds == skip:
                return False
        return True

    def ask(self, record, sql, connection):
        """What the session answers, or None after noting why there is no answer."""
        try:
            answer = self.session(connection).run(sql)
            if kept := KEPT_ORDER.match(sql):
                self.unordered = kept[1].lower() in ("false", "off", "0")
            if self.options.engine == "iceblood" and (shared := SHARED.match(sql)):
                self.shared[shared[1].lower()] = sql
                for name in self.sessions:
                    if name != connection:
                        self.sessions[name].run(sql)
            return answer, None
        except engines.Failed as e:
            return None, e
        except (engines.Crashed, engines.Hung) as e:
            result = "crashed" if isinstance(e, engines.Crashed) else "hung"
            self.failed(record, result, sql, str(e))
            self.sessions.pop(connection).close()
            self.all_broken = f"the engine {result} on line {record.line}"
        except texts.Unwritten as e:
            self.note(record, "limitation", sql, f"no text for {e}")
        return None, None

    def statement(self, record):
        wanted = record.words[0]
        connection = record.words[1] if len(record.words) > 1 else ""
        sql = self.replaced(record.sql)
        before = self.broken
        if self.sqlite and re.match(r"\s*(?:(?:create\s+(?:unique\s+)?|drop\s+)index|reindex)\b", sql, re.I):
            # The queries behind it have the same results without.
            return self.note(record, "unsupported", sql, "Iceberg tables have no indexes on columns")
        answer, error = self.ask(record, sql, connection)
        if record.line in self.found and self.found[record.line]["class"] in ("crashed", "hung"):
            return
        if wanted in ("maybe", "debug", "debug_skip"):
            self.note(record, "passed", sql)
        elif wanted == "ok":
            if error:
                self.failed(record, "error", sql, str(error), error.state)
                if self.found[record.line]["class"] == "unsupported" and self.loosen(sql, connection):
                    return
            else:
                self.note(record, "passed", sql)
                self.mends(sql)
        elif error is None:
            expected = "\n".join(record.expected)
            self.failed(record, "accepted", sql, f"expected the error {expected}")
        elif reason := self.refused(sql, str(error), error.state):
            # An error, but not because of what the test is about.
            self.note(record, reason[0], sql, f"{reason[1]}: {error}")
        elif self.cause(sql) and before:
            self.note(record, "blocked", sql, f"{self.cause(sql)}: {error}")
        else:
            expected = self.replaced("\n".join(record.expected))
            self.note(record, "passed", sql, f"expected {expected!r}, got {str(error)!r}")

    def takes_any(self, record, sql, connection, rows):
        """Whether `sql` is a LIMIT without an order, preserve_insertion_order is off, and both the rows and the expected ones
        are among those that it has without the LIMIT."""
        cut = LIMITED.match(sql)
        if not cut or not self.unordered or re.search(r"\border\s+by\b", sql, re.I):
            return False
        wanted = compare.expected_rows([self.replaced(line) for line in record.expected], len(record.words[0]), len(rows))
        if wanted is None or len(wanted) != len(rows):
            return False
        try:
            types, columns = self.session(connection).run(cut[1])
        except (engines.Failed, texts.Unwritten):
            return False
        every = collections.Counter(map(tuple, compare.shown(types, columns, None)))
        return all(collections.Counter(map(tuple, some)) <= every for some in (rows, wanted))

    def query(self, record, sql=None):
        words = record.words
        sort, connection = "nosort", ""
        if len(words) > 1:
            sort = script.SORTS.get(words[1])
            if sort is None:
                sort, connection = "nosort", words[1]
        again, sql = sql is not None, sql or self.replaced(record.sql)
        answer, error = self.ask(record, sql, connection)
        if error:
            return self.failed(record, "error", sql, str(error), error.state)
        if answer is None:
            if record.line not in self.found:
                self.failed(record, "wrong", sql, "no result")
            return None
        types, columns = answer
        rows = compare.shown(types, columns, words[0] if self.sqlite else None)
        if len(record.expected) == 1 and record.expected[0].startswith("<FILE>:"):
            return self.note(record, "limitation", sql, "the expected result is in a file")
        how, why = compare.check(record, types, rows, sort, self.threshold, self.labels, self.replaced)
        if how == "wrong" and " for the label " in why and re.search(r"\blimit\b", sql, re.I) and not re.search(r"\border\s+by\b", sql, re.I):
            # Any rows are right, not only those of the query before.
            how = "order"
        elif how == "wrong" and self.takes_any(record, sql, connection, rows):
            how = "order"
        if how in ("yes", "near"):
            self.note(record, "passed", sql, "near" if how == "near" else "")
            self.mends(sql)
        else:
            if self.sqlite and not again and re.search(r"(?<!/)/(?!/)", sql):
                # The operands are integers, though no variant for MySQL says so.
                return self.query(record, re.sub(r"/+", "//", sql))
            got = "\n".join("\t".join(row) for row in rows[:20])
            self.failed(record, how, sql, f"{why}\ngot:\n{got}")
        return None

    def require(self, record):
        name, *rest = [w.lower() for w in record.words]
        rest = [w for w in rest if not w.startswith("#")]
        ok = name in PRESENT or name in EXACT and EXACT[name](int(rest[0])) or name in self.options.require
        if not ok:
            raise Skipped("require " + " ".join([name, *rest]))

    def open(self, record):
        """load and restart: another session, on another directory or on the same one."""
        self.close()
        if record.kind == "load":
            path = self.replaced(record.words[0]) if record.words else ""
            if "read_only" in record.words or "readonly" in record.words:
                self.all_broken = self.all_broken or "a database opened for reading only"
            if self.path_exists(path) and self.options.engine != "duckdb":
                raise Skipped("a DuckDB database file")
            self.database = self.databases.setdefault(path, str(len(self.databases))) if path else f"m{record.line}"
        self.broken |= {"temp"}

    def path_exists(self, path):
        return bool(path) and os.path.isfile(path)

    def run(self, records):
        for record in records:
            kind = record.kind
            if kind == "mode":
                self.skipping += {"skip": 1, "unskip": -1}.get(record.words[0], 0)
                continue
            if self.skipping or not self.met(record):
                if kind in ("statement", "query"):
                    self.note(record, "skipped", record.sql, "mode skip" if self.skipping else "skipif or onlyif")
                continue
            if kind == "statement":
                self.statement(record)
            elif kind == "query":
                self.query(record)
            elif kind in ("loop", "foreach", "concurrentloop", "concurrentforeach"):
                # Concurrent rounds run one after the other.
                for value in script.values_of(record):
                    self.loops.append((record.words[0], self.replaced(value)))
                    try:
                        self.run(record.body)
                    except Stopped:
                        pass
                    finally:
                        self.loops.pop()
            elif kind == "continue":
                raise Stopped
            elif kind == "require":
                self.require(record)
            elif kind == "hash-threshold":
                self.threshold = int(record.words[0])
            elif kind == "halt":
                raise Skipped("halt")
            elif kind in ("load", "restart"):
                self.open(record)
            elif kind == "reconnect":
                if "" in self.sessions and self.options.engine != "duckdb":
                    self.sessions.pop("").close()
            elif kind == "sleep":
                time.sleep(min(int(record.words[0]) / {"s": 1, "m": 1e3, "u": 1e6, "n": 1e9}[record.words[1][0]], 5))
            elif kind == "test-env":
                self.names[record.words[0]] = self.replaced(record.words[1])
            elif kind == "require-env":
                raise Skipped("require-env " + record.words[0])
            elif kind == "unzip":
                source = self.replaced(record.words[0])
                given = record.words[1] if len(record.words) > 1 and record.words[1] != "NULL" else None
                target = self.replaced(given) if given else f"{self.names['TEST_DIR']}/{pathlib.Path(source).stem}"
                with gzip.open(source) as a, open(target, "wb") as b:
                    shutil.copyfileobj(a, b)
            elif kind == "set" and record.words[0] == "seed":
                self.ask(record, f"SELECT setseed({record.words[1]})", "")
            elif kind == "set" and record.words[0] == "variable":
                self.names[record.words[1]] = self.replaced(record.words[2])
            elif kind == "set" and record.words[0] in ("ignore_error_messages", "always_fail_error_messages", "query_timeout"):
                pass
            elif kind == "reset" and record.words[0] == "label":
                self.labels.pop(record.words[1], None)
            elif kind in ("tags", "require-env-not"):
                pass
            else:
                raise NotImplementedError(f"{kind} {' '.join(record.words)}")

    def all(self):
        """Runs the file, and returns what became of each of its statements and queries."""
        started = time.time()
        rest = None
        records = []
        try:
            records = script.parse(self.path, self.sqlite)
            self.run(records)
        except Skipped as e:
            rest = "skipped", str(e)
        except Exception as e:
            rest = "limitation", f"{type(e).__name__}: {e} at {traceback.extract_tb(e.__traceback__)[-1].name}"
        finally:
            try:
                self.close()
            except Exception as e:
                rest = rest or ("limitation", f"closing: {e}")
            shutil.rmtree(self.place, ignore_errors=True)
        why = rest or ("skipped", "never reached")

        def unseen(records):
            for r in records:
                if r.kind in ("statement", "query") and r.line not in self.found:
                    self.note(r, why[0], r.sql, why[1])
                unseen(r.body)

        unseen(records)
        if not records:
            self.found[0] = {"file": self.name, "line": 0, "class": "limitation", "kind": "file", "sql": "", "why": why[1]}
        return list(self.found.values()), time.time() - started


def run_file(path, options):
    os.chdir(options.root)
    return FileRun(path, options).all()


def serve(pipe, options):
    """A worker: runs the files that come until there are no more."""
    while path := pipe.recv():
        pipe.send(run_file(path, options))


def run_all(paths, options):
    """The records of all files, and (seconds, file) for each. Each worker is a process of its own, as DuckDB, which runs in it, can end it:
    the file that did is noted, and the next one gets a new process."""
    found, times, left = [], [], list(reversed(paths))
    spawn = multiprocessing.get_context("spawn")

    def work():
        process = pipe = None
        done = 0
        while True:
            try:
                path = left.pop()
            except IndexError:
                break
            if process is None:
                pipe, theirs = spawn.Pipe()
                process = spawn.Process(target=serve, args=(theirs, options), daemon=True)
                process.start()
                theirs.close()
            started = time.time()
            try:
                pipe.send(path)
                records, seconds = pipe.recv()
            except (EOFError, OSError):
                name = str(path.relative_to(options.root)) if path.is_relative_to(options.root) else str(path)
                records = [{"file": name, "line": 0, "class": "crashed", "kind": "file", "sql": "", "why": "the runner's process ended"}]
                seconds = time.time() - started
                process.join()
                process = None
            found.extend(records)
            times.append((seconds, str(path)))
            done += 1
            if len(times) % 500 == 0:
                print(f"{len(times)} of {len(paths)} files", file=sys.stderr)
            if process and done % 50 == 0:
                pipe.send(None)
                process.join()
                process = None
        if process:
            pipe.send(None)
            process.join()

    threads = [threading.Thread(target=work) for _ in range(options.jobs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return found, times


# ---- Reports ----


def files_in(places):
    for place in places:
        place = pathlib.Path(place)
        if place.is_dir():
            yield from sorted(place.rglob("*.test"))
        else:
            yield place


def table(found, group):
    """The totals of every class, by whatever `group` makes of a file's name."""
    counts = collections.defaultdict(collections.Counter)
    for r in found:
        counts[group(r["file"])][r["class"]] += 1
        counts["total"][r["class"]] += 1
    total = counts.pop("total", collections.Counter())
    names = [c for c in CLASSES if total[c]]
    lines = ["| | records | " + " | ".join(names) + " |", "|---|" + "---:|" * (len(names) + 1)]
    for name, c in [*sorted(counts.items()), ("**total**", total)]:
        lines.append(f"| {name} | {sum(c.values())} | " + " | ".join(str(c[n]) for n in names) + " |")
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("binary", help="the iceblood binary, or `duckdb` to run the files on DuckDB")
    p.add_argument("places", nargs="+", help="files, or directories of .test files")
    p.add_argument("--root", default=".", help="the directory that paths in the files start from")
    p.add_argument("--dialect", choices=["duckdb", "sqlite"], default="duckdb")
    p.add_argument("--system", default="duckdb", help="what skipif and onlyif take us for, with commas between")
    p.add_argument("--require", default="", help="more extensions that count as present, with commas between")
    p.add_argument("--jobs", type=int, default=os.cpu_count())
    p.add_argument("--timeout", type=float, default=20, help="seconds for a statement")
    p.add_argument("--memory", type=int, default=2000)
    p.add_argument("--engine-workers", type=int, default=2)
    p.add_argument("--out", help="a line of JSON for each record")
    p.add_argument("--show", type=int, default=0, help="print this many failures")
    p.add_argument("--known", help="a file with the failures that are allowed: `FILE:LINE CLASS` on each line")
    p.add_argument("--control", help="the --out of a run on DuckDB: what fails there is the runner's doing, not the engine's")
    p.add_argument("--scratch", default="/dev/shm" if os.path.isdir("/dev/shm") else None, help="where tables go")
    options = p.parse_args()
    options.engine = "duckdb" if options.binary == "duckdb" else "iceblood"
    options.binary = os.path.abspath(options.binary)
    options.root = pathlib.Path(options.root).resolve()
    options.system = set(options.system.split(","))
    options.require = set(options.require.split(","))
    paths = [p.resolve() for p in files_in(options.places)]
    if not paths:
        p.error("no files")
    found, times = run_all(paths, options)
    found.sort(key=lambda r: (r["file"], r["line"]))
    if options.control:
        with open(options.control, encoding="utf-8", errors="surrogateescape") as f:
            fails = {(r["file"], r["line"]) for r in map(json.loads, f) if r["class"] not in ("passed", "skipped")}
        for r in found:
            if (r["file"], r["line"]) in fails and r["class"] not in ("passed", "skipped", "unsupported"):
                r["class"], r["why"] = "limitation", "DuckDB doesn't pass it in this runner either: " + r["why"]
    if options.out:
        with open(options.out, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.writelines(json.dumps(r) + "\n" for r in found)

    def group(name):
        parts = pathlib.PurePath(name).parts
        return "/".join(parts[2:3]) if parts[:2] == ("test", "sql") and len(parts) > 3 else "/".join(parts[:-1]) or "."

    print(table(found, group))
    run = [r for r in found if r["class"] != "skipped"]
    passed = [r for r in run if r["class"] == "passed"]
    errors = sum(r["kind"] == "statement error" for r in passed)
    near = sum(r["why"] == "near" for r in passed)
    whole = collections.defaultdict(set)
    for r in found:
        whole[r["file"]].add(r["class"])
    print(f"\n{len(passed)} of {len(run)} records that ran passed ({100 * len(passed) / max(1, len(run)):.1f}%). {errors} of them expect an")
    print(f"error, whose words aren't compared, and {near} have doubles that differ after the digits that the file gives.")
    print(f"{sum(c == {'passed'} for c in whole.values())} of {len(whole)} files passed whole.")
    bad = [r for r in found if r["class"] in BAD]
    for r in bad[: options.show]:
        print(f"\n---- {r['class']}: {r['file']}:{r['line']}\n{r['sql']}\n>> {r['why']}")
    if options.known:
        with open(options.known, encoding="utf-8") as f:
            known = {line.split("#")[0].strip() for line in f}
        new = [r for r in bad if f"{r['file']}:{r['line']} {r['class']}" not in known]
        for r in new:
            print(f"BAD {r['class']}: {r['file']}:{r['line']}: {r['why'].splitlines()[0] if r['why'] else ''}")
        print(f"{len(new)} failures that {options.known} doesn't have")
        return 1 if new else 0
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
