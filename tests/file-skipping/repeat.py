"""Asks random questions three times in one process: the first time manifests are read as they are, then packed.
Answers and what is skipped must stay the same, and answers must equal those of a run that never counts from metadata."""
import argparse
import os
import random
import re
import subprocess
import sys
import tempfile

SKIPS = ("files", "files_pruned", "manifests", "manifests_pruned", "deletes", "groups", "groups_pruned", "counted", "proven")


def run(binary, folder, sql, *more):
    r = subprocess.run([binary, "--no-init", "--folder", folder, "--stats", *more, sql], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{sql}\n{r.stdout}{r.stderr}")
    return r.stdout, r.stdout + r.stderr


def answers(out, times):
    lines = [l for l in out.splitlines() if not re.match(r"time_us|\w+: ScanStats|scan |TransportStats", l)]
    n = len(lines) // times
    return [sorted(lines[i * n:(i + 1) * n]) for i in range(times)] if n * times == len(lines) else [lines, ["uneven"]]


def skipped(told):
    return [tuple(int(re.search(rf"\b{k}: (\d+)", l)[1]) for k in SKIPS) for l in re.findall(r"ScanStats (.*)", told)]


def fill(binary, folder, version, inserts, rng):
    """Small files in several manifests, with nulls, NaN, a file of only nulls, a column added later, and deletes."""
    s = [f"CREATE TABLE t{version} (k BIGINT, d DATE, s VARCHAR, f DOUBLE, p INTEGER) PARTITIONED BY (p, month(d)) WITH ('format-version'='{version}')"]
    for j in range(inserts):
        if j == inserts // 2:
            s.append(f"ALTER TABLE t{version} ADD COLUMN late BIGINT")
        n, late = rng.randrange(1, 400), ", i" if j >= inserts // 2 else ""
        k = "NULL" if j % 7 == 3 else f"CASE WHEN i % 11 = {j % 11} THEN NULL ELSE i * {j + 1} END"
        s.append(f"""INSERT INTO t{version} SELECT {k}, DATE '2024-01-01' + CAST(i % {rng.randrange(1, 90)} AS INTEGER), 'text ' || (i % {j + 1}),
            CASE WHEN i % 13 = 5 THEN 'nan'::DOUBLE ELSE i / 7.0 END, {rng.choice(['NULL', 'CAST(i % 3 AS INTEGER)', str(j % 4)])}{late} FROM range({n}) r(i)""")
        if j % 5 == 4:
            s.append(f"DELETE FROM t{version} WHERE k % {rng.randrange(20, 60)} = 7")
    run(binary, folder, ";\n".join(s))


def question(rng, table):
    def test():
        c = rng.randrange(1500)
        day = f"DATE '2024-0{rng.randrange(1, 5)}-{rng.randrange(10, 28)}'"
        return rng.choice([
            f"k {rng.choice(['<', '>', '=', '<='])} {c}", f"k BETWEEN {c} AND {c + rng.randrange(300)}", "k IS NULL", "k IS NOT NULL", f"d >= {day}", f"d = {day}",
            f"p = {rng.randrange(5)}", "p IS NULL", "p IS NOT NULL", f"s = 'text {rng.randrange(40)}'", f"s LIKE 'text {rng.randrange(9)}%'", f"f < {rng.randrange(60)}", "f = 'nan'::DOUBLE",
            f"late > {rng.randrange(300)}", "late IS NULL", f"k IN ({c}, {c // 2}, {c // 3})", f"(k < {c // 4} OR p = {rng.randrange(4)})"])
    where = " AND ".join(test() for _ in range(rng.randrange(3)))
    where = f" WHERE {where}" if where else ""
    what, group = rng.choice([("count(*)", ""), ("count(*), count(k), count(late)", ""), ("count(s)", ""), ("sum(k), count(*)", ""), ("min(k), max(d), min(s)", ""),
                              ("p, count(*)", " GROUP BY p"), ("p, count(*), count(k)", " GROUP BY p"), ("count(DISTINCT s)", ""), ("k, d, s, p", ""), ("late, count(*)", " GROUP BY late")])
    return f"SELECT {what} FROM {table}{where}{group}"


def main():
    a = argparse.ArgumentParser()
    a.add_argument("binary")
    a.add_argument("--questions", type=int, default=300)
    a.add_argument("--seed", type=int, default=1)
    a = a.parse_args()
    binary, rng, wrong = os.path.abspath(a.binary), random.Random(a.seed), 0
    with tempfile.TemporaryDirectory() as folder:
        for version in (2, 3):
            fill(binary, folder, version, 40, rng)
        for _ in range(a.questions):
            sql = question(rng, f"t{rng.choice([2, 3])}")
            out, told = run(binary, folder, ";".join([sql] * 3))
            got, plain = answers(out, 3), answers(run(binary, folder, sql, "--without", "counts,skip")[0], 1)
            some = skipped(told)
            each = len(some) // 3
            if not got[0] == got[1] == got[2] == plain[0] or not some[:each] == some[each:2 * each] == some[2 * each:]:
                wrong += 1
                print(f"{sql}\n  {got}\n  {plain}\n  {some}"[:2000])
    print(f"{a.questions} questions, {wrong} wrong")
    sys.exit(wrong > 0)


main()
