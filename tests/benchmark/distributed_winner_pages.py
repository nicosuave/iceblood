#!/usr/bin/env python3
"""Run the real coordinator, workers and cleanup against faulted S3 winner pages.

    python3 tests/benchmark/distributed_winner_pages.py ./iceblood
"""
import argparse
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import tempfile
import threading

from distributed import invoke, reap_engines
from distributed_coordinator_loss import wait_for
from distributed_expiry import Exchange, names, storage
from distributed_object_store import etag


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, separators=(",", ":")).encode()


def index(body):
    refs = [r for r in json.loads(body).get("records", []) if r["name"] == "winner-index"]
    if not refs:
        return None
    ref, = refs
    if ref["page_version"] != 1 or any(n.endswith(".winner") for n in names(body)) or len(body) > 4096:
        raise RuntimeError(f"invalid indexed head: {body[:120]}")
    return ref["digest"]


def legacy(q, count=32):
    # Build a pre-index head with two real producers and additional layouts.
    # Both owners must be selected through the new code after takeover.
    files = q.crash()
    state = json.loads(files[q.head])
    refs = [r for r in state["records"] if not r["name"].startswith("owner-")]
    producers = [r for r in refs if r["name"].startswith("producer-")]
    if len(producers) != 2 or any("page_version" in r for r in refs):
        raise RuntimeError("unexpected small head")
    sample = json.loads(files[q.root + "/records/" + producers[0]["digest"]])
    with q.store.lock:
        for i in range(count - len(producers)):
            key = "producer-" + digest(str(i).encode()) + ".winner"
            body = encode(dict(sample, key=key))
            q.store.put(q.root + "/records/" + digest(body), body, None, "*")
            refs.append({"name": key, "digest": digest(body)})
        state.update(records=refs, revision=state["revision"] + 1, seal="")
        state["seal"] = digest(encode(state))
        if q.store.put(q.head, encode(state), etag(files[q.head]), None) != 200:
            raise RuntimeError("failed to seed legacy head")
    return {r["name"]: r["digest"] for r in refs if r["name"].endswith(".winner")}


def fail_resume(q):
    with q.coordinator() as proc:
        return q.finish(proc, fail=True)


def damaged_upload(q, expected):
    store = q.store
    damaged = {}

    def corrupt(key, body):
        if key.startswith(q.root + "/pages/"):
            with store.lock:
                damaged[key] = body
                store.objects[key] = b"!" + body[1:]

    store.after_put = corrupt
    try:
        with q.workers():
            fail_resume(q)
        head = q.files()[q.head]
        actual = {r["name"]: r["digest"] for r in json.loads(head)["records"] if r["name"].endswith(".winner")}
        if not damaged or index(head) or expected != actual or "result" in names(head):
            raise RuntimeError("published or lost bindings despite damaged page upload")
    finally:
        with store.lock:
            store.after_put = None
            store.objects.update(damaged)


def read_tree(q, root):
    files = q.files()
    winners, leaves = {}, {}

    def visit(d, prefix):
        key = q.root + "/pages/" + d
        body = files[key]
        page = json.loads(body)
        if digest(body) != d or len(body) > 8192 or page["prefix"] != prefix or len(prefix) > 8:
            raise RuntimeError("wrong page identity")
        for slot, child in enumerate(page.get("children", [])):
            if child:
                visit(child, prefix + format(slot, "x"))
        for ref in page.get("records", []):
            name = ref["name"]
            if name in winners or not digest(name.encode()).startswith(prefix):
                raise RuntimeError("duplicate or misplaced binding")
            winners[name] = ref["digest"]
            leaves[name] = key
            saved = files[q.root + "/records/" + ref["digest"]]
            if digest(saved) != ref["digest"] or json.loads(saved)["key"] != name:
                raise RuntimeError("winner name or digest changed")

    visit(root, "")
    return winners, leaves


def select_owners(q, expected, race):
    store = q.store
    sent, heartbeat = threading.Event(), threading.Event()
    first = len(store.audit)
    start = len(store.heads)

    def before(key, body):
        if key != q.head:
            return
        if "result" in names(body):
            # Leave both paged winners recoverable after a failed result CAS.
            store.deny = lambda actor, method, path: method == "PUT" and path == q.head
        elif race and index(body) and not heartbeat.is_set():
            sent.set()
            heartbeat.wait(10)

    def after(key, body):
        if key == q.head and sent.is_set() and not index(body):
            heartbeat.set()

    store.before_put, store.after_put = before, after
    if race:
        store.drop = lambda key, body: key == q.head and bool(index(body))
    else:
        store.drop = lambda key, body: key.startswith(q.root + "/pages/")
    try:
        with q.workers():
            fail_resume(q)
    finally:
        store.deny = store.before_put = store.after_put = store.drop = None
    audit = store.audit[first:]
    if race and (not heartbeat.is_set() or q.head not in store.dropped or not any(
            op.key == q.head and op.match and op.status == 412 for op in audit)):
        raise RuntimeError("missing heartbeat conflict or lost root acknowledgement")
    if not race and not any(key.startswith(q.root + "/pages/") for key in store.dropped):
        raise RuntimeError("lost page acknowledgement was not exercised")
    if not any(op.key == q.head and op.status == 403 for op in audit):
        raise RuntimeError("result publication failure was not exercised")
    if any(op.create != "*" for op in audit if op.method == "PUT" and "/pages/" in op.key):
        raise RuntimeError("unconditional page overwrite")
    roots = list(dict.fromkeys(index(body) for key, body in store.heads[start:] if key == q.head and index(body)))
    if len(roots) != (2 if race else 3) or index(q.files()[q.head]) != roots[-1]:
        raise RuntimeError(f"wrong root sequence {roots}")
    if not race:
        # A legacy head already over the inline limit moves on takeover,
        # even before either owner can publish a new selection.
        if read_tree(q, roots.pop(0))[0] != expected:
            raise RuntimeError("lost legacy selections on takeover")
    previous = expected
    for root in roots:
        winners, leaves = read_tree(q, root)
        if len(winners) != len(previous) + 1 or not previous.items() <= winners.items():
            raise RuntimeError("lost selection during concurrent publication")
        previous = winners
    producer = next(n for n in expected if n.startswith("producer-"))
    return roots[-1], leaves[producer]


def recover(q):
    expected = legacy(q)
    damaged_upload(q, expected)
    root, leaf = select_owners(q, expected, True)
    store = q.store
    calls = list(q.calls)
    with q.workers():
        for path, bad in [(q.root + "/pages/" + root, None), (leaf, b"changed")]:
            with store.lock:
                original = store.objects.pop(path)
                if bad is not None:
                    store.objects[path] = bad
            try:
                first = len(store.audit)
                log = fail_resume(q)
                read = any(op.key == path and op.method == "GET" and op.status == (404 if bad is None else 200)
                           for op in store.audit[first:])
                if (not read or q.calls != calls or index(q.files()[q.head]) != root
                        or "result" in names(q.files()[q.head])):
                    raise RuntimeError(f"missing or corrupt committed page treated as a miss: {log}")
            finally:
                with store.lock:
                    store.objects[path] = original
        log = q.run()
        if (q.calls != calls or "durable producers: 2 restored of 2" not in log
                or "durable owners: 2 restored of 2" not in log):
            raise RuntimeError(f"lost paged tasks on restart: {log}")
    if index(q.files()[q.head]) or any("/pages/" in path for path in q.files()):
        raise RuntimeError("completed result retained winner pages")
    q.replay()
    print("ok legacy split, verified pages, heartbeat race, lost CAS reply, corruption, recovery and compaction")


def delayed_owner(q):
    # Hold the second reply beyond one entire burst of conditional conflicts.
    # The watchdog must resume on its own, then interrupt the held RPC on loss.
    store = q.store
    q.pause = "owner", 2
    with q.workers(), q.coordinator(workers=1) as leader:
        try:
            wait_for(leader, q.held.is_set, "second owner reply")
            wait_for(leader, lambda: any(n.startswith("owner-") for n in names(q.files()[q.head])),
                     "first owner checkpoint")
            with store.lock:
                initial = json.loads(store.objects[q.head])
                start = len(store.audit)
                store.head_conflicts = 5
            wait_for(leader, lambda: json.loads(q.files()[q.head])["revision"] >= initial["revision"] + 2,
                     "renewals after conflicting PUTs")
            with store.lock:
                body = store.objects[q.head]
                state = json.loads(body)
                if (state["generation"] != initial["generation"] or state["records"] != initial["records"]
                        or sum(op.key == q.head and op.status == 409 for op in store.audit[start:]) != 5):
                    raise RuntimeError("renewal changed the generation or selected tasks")
                state.update(generation=secrets.token_hex(16), revision=state["revision"] + 1, seal="")
                state["seal"] = digest(encode(state))
                successor = encode(state)
                if store.put(q.head, successor, etag(body), None) != 200:
                    raise RuntimeError("failed to replace stalled leader")
            leader.wait(timeout=8)
            q.finish(leader, fail=True)
            if q.files()[q.head] != successor:
                raise RuntimeError("a fenced leader changed the successor's head")
        finally:
            q.release.set()
            store.head_conflicts = 0
    print("ok heartbeat recovered after five conflicts and fenced a delayed owner before its reply")


def abandon(q):
    expected = legacy(q, 33)
    select_owners(q, expected, False)
    foreign = q.root + "/pages/" + digest(b"foreign") + ".backup"
    with q.store.lock:
        q.store.put(foreign, b"foreign", None, "*")
    q.age()
    subprocess.run([q.a.binary, "--workers", "2", "--memory", "256", "--cleanup-abandoned",
                    "--recovery-store", q.prefix], env=q.client, check=True, timeout=40)
    q.collected({foreign: b"foreign"})
    if index(q.files()[q.head]):
        raise RuntimeError("expired head retained a pointer to reclaimed pages")
    q.refuse()
    print("ok abandonment dropped the index and collected only reserved page keys")


def check(a, directory):
    with storage(False) as (env, store):
        root = "s3://bucket/pages-" + secrets.token_hex(8)
        invoke(a.binary, env, """CREATE TABLE t(k BIGINT);
            INSERT INTO t SELECT i%6000 FROM range(0,12000) t(i);
            INSERT INTO t SELECT i%6000 FROM range(12000,24000) t(i)""", a.workers, folder=root + "/input")
        sql = f"SELECT k,count(*) n FROM '{root}/input/t/metadata/v3.metadata.json' GROUP BY k ORDER BY k"
        delayed_owner(Exchange(a, directory, store, env, root + "/exchange", sql))
        recover(Exchange(a, directory, store, env, root + "/exchange", sql))
        abandon(Exchange(a, directory, store, env, root + "/exchange", sql))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    args.binary = args.binary.resolve(strict=True)
    args.workers = 4
    args.lease_ms = 1000
    args.temp_only = True
    with reap_engines(), tempfile.TemporaryDirectory() as folder:
        check(args, Path(folder).resolve())
