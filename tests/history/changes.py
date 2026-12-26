"""What `table_changes` says of tables changed at random, against the rows of every snapshot counted here, and its two
other forms: net changes and updates. changes.py ICEBLOOD [SEED [STEPS]]"""
import collections, csv, io, os, random, subprocess, sys, tempfile

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
STEPS = int(sys.argv[3]) if len(sys.argv) > 3 else 40
ROOT = tempfile.mkdtemp(prefix="iceblood-changes-")
R = random.Random(SEED)
Counter = collections.Counter


def ice(q, ok=True):
    r = subprocess.run([BIN, "--folder", ROOT, q], capture_output=True, text=True)
    if (r.returncode == 0) != ok:
        raise SystemExit(f"seed {SEED} {'FAILED' if ok else 'DID NOT FAIL'} {q}\n{r.stderr}{r.stdout}")
    return [tuple(x) for x in csv.reader(io.StringIO(r.stdout))][1:] if ok else r.stderr


def expected(states, start, end):
    """The rows that each change from state `start` to state `end` added and removed."""
    out = Counter()
    for k, i in enumerate(range(start + 1, end + 1)):
        for row, n in (states[i][1] - states[i - 1][1]).items():
            out[row + ("INSERT", str(k), states[i][0])] += n
        for row, n in (states[i - 1][1] - states[i][1]).items():
            out[row + ("DELETE", str(k), states[i][0])] += n
    return out


def net(changes):
    runs = collections.defaultdict(list)
    for (*row, kind, k, snapshot), n in changes.items():
        runs[tuple(row)].append((int(k), n if kind == "INSERT" else -n, snapshot))
    out = Counter()
    for row, steps in runs.items():
        left, first = 0, None
        for k, n, snapshot in sorted(steps):
            if left == 0 or (left < 0) != (left + n < 0):
                first = (str(k), snapshot)
            left += n
        if left:
            out[row + ("INSERT" if left > 0 else "DELETE",) + first] = abs(left)
    return out


def updates(changes):
    """Pairs of one row removed and one added with the same key."""
    sides = collections.defaultdict(Counter)
    for (key, b, kind, k, _), n in changes.items():
        sides[key, k][kind] += n
    out = Counter()
    for (key, b, kind, k, snapshot), n in changes.items():
        s = sides[key, k]
        if s["DELETE"] == s["INSERT"] == 1:
            kind = {"DELETE": "UPDATE_BEFORE", "INSERT": "UPDATE_AFTER"}[kind]
        out[key, b, kind, k, snapshot] += n
    return out


rows = 0
for version, mode, partition in [(2, "copy-on-write", ""), (2, "merge-on-read", "partitioned by (bucket(3, a))"), (3, "merge-on-read", ""), (3, "copy-on-write", "partitioned by (a)")]:
    t = f"t{rows}"
    # A changelog tells texts apart by their bytes, whatever the collation.
    collated = " collate nocase" if R.random() < 0.5 else ""
    ice(f"create table {t} (a int, b text{collated}) {partition} with ('format-version' = {version}, 'write.delete.mode' = '{mode}', 'write.update.mode' = '{mode}', 'write.merge.mode' = '{mode}')")
    # The snapshots that change rows, and the rows of each.
    states, wide = [("", Counter())], False
    for step in range(STEPS):
        k, n = R.random(), R.randint(0, 30)
        if k < 0.4:
            q = f"insert into {t} (a, b) values " + ", ".join(f"({R.choice([R.randint(0, 30), 'null'])}, '{R.choice('xXyz')}')" for _ in range(R.randint(1, 6)))
        elif k < 0.55:
            q = f"delete from {t} where a % 7 = {n % 7}"
        elif k < 0.75:
            q = f"update {t} set b = b || '+' where a between {n} and {n + 5}"
        elif k < 0.8:
            q = f"merge into {t} using (select {n} a, 'm' b) s on {t}.a = s.a when matched then delete when not matched then insert (a, b) values (s.a, s.b)"
        elif k < 0.82:
            q = f"alter table {t} set partitioned by (truncate(1, b))"
        else:
            q = f"call {R.choice(['rewrite_data_files', 'rewrite_position_delete_files'])}('{t}', options => map('rewrite-all', 'true'))"
        before = ice(f"select count(*) from {t}.snapshots")
        ice(q)
        last = ice(f"select snapshot_id, operation from {t}.snapshots where snapshot_id = (select snapshot_id from {t}.refs where name = 'main')")
        if ice(f"select count(*) from {t}.snapshots") == before or last[0][1] == "replace":
            continue
        states.append((last[0][0], Counter(ice(f"select a, b from {t}"))))
    end = len(states) - 1
    for _ in range(6):
        start, stop = sorted(R.sample(range(end + 1), 2)) if _ else (0, end)
        span = ", ".join(([f"start_snapshot_id => {states[start][0]}"] if start else []) + ([f"end_snapshot_id => '{states[stop][0]}'"] if stop < end or R.random() < 0.5 else []))
        span = f", {span}" if span else ""
        want = expected(states, start, stop)
        got = Counter(ice(f"select * from table_changes('{t}'{span})"))
        assert got == want, (SEED, t, span, got - want, want - got)
        rows += sum(got.values())
        some = ice(f"select * from table_changes('{t}'{span}) where _change_ordinal > 1 and _change_type = 'INSERT' and a < 20")
        assert Counter(some) == Counter({r: n for r, n in want.items() if int(r[3]) > 1 and r[2] == "INSERT" and r[0] != "NULL" and int(r[0]) < 20}), (SEED, t, span)
        got = Counter(ice(f"select * from table_changes('{t}'{span}, net_changes => true)"))
        assert got == net(want), (SEED, t, span, "net", got - net(want), net(want) - got)
        got = Counter(ice(f"select * from table_changes('{t}'{span}, identifier_columns => ['a'])"))
        assert got == updates(want), (SEED, t, span, "updates", got - updates(want), updates(want) - got)
    # As Spark's procedure, whose view then goes on by itself.
    assert ice(f"call system.create_changelog_view(table => '{t}', options => map('start-snapshot-id', '{states[1][0]}'))") == [(f"{t}_changes",)]
    ice(f"insert into {t} (a, b) values (77, 'later')")
    assert Counter(r[:3] for r in ice(f"select * from {t}_changes where b = 'later'")) == Counter([("77", "later", "INSERT")])
    # What came before the oldest snapshot that is left can't be told, unless that only added rows.
    ice(f"delete from {t} where a = 77")
    ice(f"call expire_snapshots(table => '{t}', snapshot_ids => array({', '.join(r[0] for r in ice(f'select snapshot_id from {t}.snapshots order by committed_at, snapshot_id') if r[0] != ice(f"select snapshot_id from {t}.refs")[0][0])}))")
    assert "has expired" in ice(f"select * from table_changes('{t}')", ok=False)
print(f"{rows} changes agree")
