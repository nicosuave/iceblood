#!/usr/bin/env python3
"""Check partial admission, FIFO retries and single-slot progress using real HTTP workers.

    python3 tests/benchmark/distributed_progress_tests.py ./iceblood
"""
import argparse
from pathlib import Path
import secrets
import tempfile

from distributed import reap_engines
from distributed_progress import cluster, complete, coordinator, request, setup


def check(binary, folder):
    host, client, roots, queries = setup(binary, folder)
    sql, answer = queries[0]
    events = []

    def observe(owner, path, body, headers):
        if path.startswith("/v1/shuffle/"):
            action = path.split("/")[4]
            if action in ("reserve", "release", "begin", "buffer"):
                events.append((action, owner))
        return False

    def sealed(command, grants):
        events.clear()
        with coordinator(command, client, roots[2], sql, 1) as proc:
            complete(proc, answer, False)
        prefix = [("reserve", i) for i in range(grants)]
        if (sorted(events[:grants]) != prefix or sorted(events[grants:grants+2]) != [("release", 0), ("release", 1)]
                or sorted(events[grants+2:]) != [("begin", i) for i in (0, 0, 1, 1)]):
            raise RuntimeError(f"unexpected release or dispatch order: {events}")
        if any(roots[2].iterdir()):
            raise RuntimeError("coordinator retained sealed exchange files")

    with cluster(binary, host, roots, observe) as (command, targets):
        def post(owner, query, action, expected=b"ok"):
            path = f"/v1/shuffle/{query}/{action}"
            got = request(targets[owner], host["ICEBLOOD_TOKEN"], "POST", path)
            if got != expected:
                raise RuntimeError(f"worker {owner} {path}: expected {expected!r}, got {got!r}")

        # Only the second worker is occupied. The CLI must give back its
        # first grant and its queue position on the second before dispatch.
        holder, older, newer = [secrets.token_hex(16) for _ in range(3)]
        for owner, query in ((1, holder), (0, older), (1, older), (1, newer)):
            post(owner, query, "open", bytes(roots[owner] / f"iceblood-shuffle-{query}"))
        post(1, holder, "reserve")
        post(1, holder, "buffer/1/1")
        sealed(command, 2)
        post(0, older, "reserve")
        post(0, older, "buffer/1/0")
        post(1, older, "reserve", b"wait")
        post(1, newer, "reserve", b"wait")
        post(1, holder, "close")
        post(1, newer, "reserve", b"wait")
        post(1, older, "reserve")
        post(1, older, "buffer/1/1")
        post(1, older, "release")
        post(1, newer, "reserve")
        post(1, newer, "buffer/1/1")
        for owner, query in ((0, older), (1, older), (1, newer)):
            post(owner, query, "close")
        with coordinator(command, client, roots[3], sql, 1) as proc:
            complete(proc, answer, True)
        if any(any(root.iterdir()) for root in roots):
            raise RuntimeError("partial admission leaked exchange files")
        print("ok partial grant released, held inbox isolated, FIFO retries and buffered readmission")

    with cluster(binary, host, roots, observe, slots=1) as (command, _):
        sealed(command, 2)
        if any(any(root.iterdir()) for root in roots):
            raise RuntimeError("single-slot execution leaked exchange files")
        print("ok one slot per worker, no receiver grant, sealed execution and cleanup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with reap_engines(), tempfile.TemporaryDirectory() as tmp:
        check(args.binary.resolve(strict=True), Path(tmp).resolve())
