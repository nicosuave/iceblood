"""Report reuse from a single blood test --json --slowest 10 invocation."""
from collections import Counter
import json
import os
import sys


def summary(report):
    profile = "release" if report["release"] else "dev"
    yield f"### Blood tests ({profile})"
    yield ""
    yield " ".join(f"{k}={report[k]}" for k in ("picked", "executed", "cached", "passed", "failed", "skipped", "refused"))
    yield ""
    yield "| Tier | Selected | Cached |"
    yield "| --- | ---: | ---: |"
    selected, cached = Counter(), Counter()
    for row in report["choices"]:
        tier = row["tier"] or "Unprepared"
        for flag in ("process", "fibers"):
            if row[flag]:
                tier += " + " + flag
        selected[tier] += 1
        cached[tier] += row["cached"]
    for tier in sorted(selected):
        yield f"| {tier} | {selected[tier]} | {cached[tier]} |"
    yield ""


def render(report):
    text = "\n".join(summary(report)) + "\n"
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as out:
            out.write(text)

    for row in report.get("slowest") or []:
        print(f"{row['elapsed_ms']:7} ms  {row['name']}")
    for field in ("expect_notes", "exclusions", "refusals"):
        for note in report.get(field) or []:
            print(f"{field}: {note}")
    for row in report["choices"]:
        observed = row.get("observation") or {}
        if row.get("refusal") or observed.get("stop") != "Complete" or observed.get("stdout") or observed.get("stderr"):
            print(json.dumps(row, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    data = sys.stdin.buffer.read()
    try:
        report = json.loads(data)
        render(report)
    except (ValueError, KeyError, TypeError):
        # A compiler error may produce a diagnostic instead of a test receipt.
        sys.stderr.buffer.write(data)
        sys.exit("Blood did not produce a test receipt")
    sys.exit(report["exit_code"])
