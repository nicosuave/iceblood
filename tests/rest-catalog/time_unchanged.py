"""time_unchanged.py OLD NEW [SNAPSHOTS]: how long the server takes for a query of one small table whose metadata names thousands of
snapshots, and for one of an earlier snapshot, in two builds that take turns. The catalog is on this machine, so a network's time to send the metadata comes on top."""
import statistics, sys, time
import boto3
import unchanged as u

builds, snapshots = sys.argv[1:3], sys.argv[3] if len(sys.argv) > 3 else '5000'
with u.store() as store:
    worlds = []
    for b in builds:
        w = u.World(store, b, SNAPSHOTS=snapshots); worlds.append(w)
        w.run('create table t (a int); insert into t values (1), (2)')
        w.ask('select count(*) as n from t')
    firsts = [w.ask('select max(snapshot_id) from t.snapshots') for w in worlds]
    for what, at in (('now', ''), ('earlier', ' at (version => {})')):
        took = [[] for _ in worlds]
        for _ in range(30):
            for w, first, ts in zip(worlds, firsts, took):
                t = time.perf_counter(); w.ask('select sum(a) as n from t' + at.format(first)); ts.append((time.perf_counter() - t) * 1e3)
        for b, w, ts in zip(builds, worlds, took): print(f'{b}, {what}: median {statistics.median(ts):.1f} ms, least {min(ts):.1f} ms, metadata sent {w.counts()[0]} times')
    for w in worlds: w.close()
