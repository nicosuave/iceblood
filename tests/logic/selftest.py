#!/usr/bin/env python3
"""Checks that run.py notices failures: records with right and with wrong expectations, each of which has to end up in its class.

selftest.py ICEBLOOD
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent

# (class, record). A record follows from the ones before it, as in a file.
RECORDS = [
    ("passed", "statement ok\nCREATE TABLE t AS SELECT * FROM (VALUES (1, 'a', 0.5), (2, NULL, 1.5), (3, '', 2.5)) v(i, s, d)"),
    # Values.
    ("passed", "query ITR\nSELECT i, s, d FROM t ORDER BY i\n----\n1\ta\t0.5\n2\tNULL\t1.5\n3\t(empty)\t2.5"),
    ("passed", "query II\nSELECT i, i * 2 FROM t ORDER BY i\n----\n1\n2\n2\n4\n3\n6"),
    ("wrong", "query ITR\nSELECT i, s, d FROM t ORDER BY i\n----\n1\ta\t0.5\n2\tNULL\t1.5\n3\t(empty)\t2.4"),
    ("wrong", "query T\nSELECT s FROM t ORDER BY i\n----\na\n(empty)\n(empty)"),
    ("wrong", "query T\nSELECT s FROM t ORDER BY i\n----\na\nNULL\nNULL"),
    ("wrong", "query I\nSELECT 9007199254740993\n----\n9007199254740992"),
    ("wrong", "query I\nSELECT 1.25::DECIMAL(4,2)\n----\n1.26"),
    ("wrong", "query I\nSELECT i = 1 FROM t WHERE i = 1\n----\nfalse"),
    ("passed", "query I\nSELECT i = 1 FROM t WHERE i = 1\n----\ntrue"),
    ("wrong", "query I\nSELECT 'NaN'::DOUBLE\n----\n0"),
    ("wrong", "query I\nSELECT 'inf'::DOUBLE\n----\n-inf"),
    # The number of rows and columns.
    ("wrong", "query I\nSELECT i FROM t ORDER BY i\n----\n1\n2"),
    ("wrong", "query I\nSELECT i FROM t ORDER BY i\n----\n1\n2\n3\n4"),
    ("wrong", "query I\nSELECT i FROM t WHERE i > 5\n----\n1"),
    ("wrong", "query I\nSELECT i FROM t ORDER BY i\n----"),
    ("passed", "query I\nSELECT i FROM t WHERE i > 5\n----"),
    ("wrong", "query II\nSELECT i FROM t WHERE i = 1\n----\n1\t1"),
    ("wrong", "query I\nSELECT i, i FROM t WHERE i = 1\n----\n1"),
    # Order.
    ("order", "query I\nSELECT i FROM t ORDER BY i\n----\n3\n2\n1"),
    ("passed", "query I rowsort\nSELECT i FROM t ORDER BY i DESC\n----\n1\n2\n3"),
    ("wrong", "query I rowsort\nSELECT i FROM t\n----\n1\n2\n2"),
    # Two rows whose values are the same ones, in other places.
    ("wrong", "query II rowsort\nSELECT i, 4 - i FROM t WHERE i <> 2\n----\n1\t1\n3\t3"),
    ("passed", "query II valuesort\nSELECT i, 4 - i FROM t WHERE i <> 2\n----\n1\n1\n3\n3"),
    # Hashes and labels: the MD5 of 1, 2 and 3 with a line break after each.
    ("passed", "query I\nSELECT i FROM t ORDER BY i\n----\n3 values hashing to c0710d6b4f15dfa88f600b0e6b624077"),
    ("wrong", "query I\nSELECT i + 1 FROM t ORDER BY i\n----\n3 values hashing to c0710d6b4f15dfa88f600b0e6b624077"),
    ("passed", "query I nosort same\nSELECT i FROM t ORDER BY i\n----"),
    ("wrong", "query I nosort same\nSELECT i + 1 FROM t ORDER BY i\n----"),
    # Patterns.
    ("passed", "query T\nSELECT 'abc'\n----\n<REGEX>:a.*"),
    ("wrong", "query T\nSELECT 'abc'\n----\n<REGEX>:b.*"),
    ("wrong", "query T\nSELECT 'abc'\n----\n<!REGEX>:a.*"),
    # Errors.
    ("passed", "statement error\nSELECT nothing FROM t\n----\nBinder Error"),
    ("accepted", "statement error\nSELECT i FROM t\n----\nBinder Error"),
    ("error", "statement ok\nSELECT nothing FROM t"),
    ("error", "query I\nSELECT nothing FROM t\n----\n1"),
    # Not counted as passed.
    ("skipped", "skipif duckdb\nquery I\nSELECT 1\n----\n1"),
    ("skipped", "onlyif sqlite\nquery I\nSELECT 1\n----\n2"),
    ("unsupported", "statement ok\nEXPLAIN SELECT nothing FROM t"),
    ("unsupported", "statement error\nCREATE INDEX x ON t (i, nothing)\n----"),
    # The table is there, without the reference.
    ("unsupported", "statement ok\nCREATE TABLE keyed(i INTEGER PRIMARY KEY, j INTEGER CHECK (j > 0) REFERENCES t (i), UNIQUE (j))"),
    ("passed", "statement ok\nINSERT INTO keyed VALUES (1, 2), (2, 3)"),
    ("wrong", "query II\nSELECT * FROM keyed ORDER BY i\n----\n1\t2\n2\t4"),
    ("passed", "query II\nSELECT * FROM keyed ORDER BY i\n----\n1\t2\n2\t3"),
    ("accepted", "statement error\nSELECT i FROM keyed\n----\nBinder Error"),
    ("passed", "statement error\nINSERT INTO keyed VALUES (1, 9)\n----\nConstraint Error: Duplicate key"),
    ("unsupported", "statement error\nINSERT INTO keyed VALUES (9, 9)\n----\nConstraint Error: Violates foreign key constraint"),
    ("blocked", "query I\nSELECT count(*) FROM keyed\n----\n2"),
    ("wrong", "query I\nSELECT count(*) FROM t\n----\n2"),
    # A failure in one round of a loop counts, whichever it is.
    ("wrong", "loop k 0 3\n\nquery I\nSELECT ${k} % 2\n----\n0\n\nendloop"),
    ("passed", "foreach k 4 5\n\nquery I\nSELECT ${k} > 3\n----\n1\n\nendloop"),
    # What needs something that failed.
    ("error", "statement ok\nCREATE TABLE u AS SELECT nothing FROM t"),
    ("blocked", "query I\nSELECT count(*) FROM u\n----\n1"),
    ("passed", "query I\nSELECT count(*) FROM t\n----\n3"),
    # A LIMIT may take any rows once the order of insertion doesn't count, but only rows that are there.
    ("wrong", "query I\nSELECT i FROM t LIMIT 1\n----\n3"),
    ("passed", "statement ok\nSET preserve_insertion_order = false"),
    ("order", "query I\nSELECT i FROM t LIMIT 1\n----\n3"),
    ("wrong", "query I\nSELECT i FROM t LIMIT 1\n----\n4"),
    ("wrong", "query I\nSELECT i FROM t LIMIT 2\n----\n3\n3"),
    ("wrong", "query I\nSELECT i FROM t LIMIT 2\n----\n3"),
    ("wrong", "query I\nSELECT i FROM t ORDER BY i LIMIT 1\n----\n3"),
    ("passed", "statement ok\nSET preserve_insertion_order = true"),
    ("wrong", "query I\nSELECT i FROM t LIMIT 1\n----\n3"),
    ("skipped", "require something_else\n\nquery I\nSELECT 1\n----\n1"),
]


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    binary = os.path.abspath(sys.argv[1])
    with tempfile.TemporaryDirectory(dir=os.environ.get("ICEBLOOD_TESTS")) as place:
        place = pathlib.Path(place)
        text, wanted = "", {}
        for kind, record in RECORDS:
            at = text.count("\n") + 1
            lines = record.split("\n")
            wanted[at + next(i for i, line in enumerate(lines) if line.startswith(("statement", "query")))] = kind, record
            text += record + "\n\n"
        (place / "self.test").write_text(text)
        out = place / "out.jsonl"
        done = subprocess.run(
            [sys.executable, HERE / "run.py", binary, place / "self.test", "--root", place, "--out", out, "--jobs", "1"],
            capture_output=True, text=True,
        )  # fmt: skip
        if not out.exists():
            print("BAD run.py ended early\n" + done.stdout + done.stderr)
            return 1
        found = {r["line"]: r for r in map(json.loads, out.read_text().splitlines())}
        bad = 0
        for line in sorted(wanted.keys() | found.keys()):
            kind, record = wanted.get(line, ("nothing", ""))
            got = found.get(line, {"class": "nothing", "why": ""})
            if got["class"] != kind:
                bad += 1
                print(f"BAD expected {kind}, got {got['class']}: {got['why']}\n{record}\n")
        if done.returncode == 0:
            bad += 1
            print("BAD run.py ended without an error, but there are failures")
    print(f"{len(RECORDS)} records, {bad} in the wrong class")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
