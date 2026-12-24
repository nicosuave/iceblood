"""Time and peak memory of statements that change most rows of a table, for one or more builds of iceblood.

    changes_speed.py [--rows N] [--memory MB] [--rounds N] [--steps WORD] ICEBLOOD...

Every statement gets a new table in a local folder. The time is that of the process, the peak its resident set. Builds
take turns, and the best of the rounds counts. At the end of each statement the builds have to agree on the table.
"""
import argparse, os, shutil, subprocess, sys, tempfile, time

a = argparse.ArgumentParser()
a.add_argument("builds", nargs="+"); a.add_argument("--rows", type=int, default=20_000_000); a.add_argument("--memory", type=int, default=2000)
a.add_argument("--rounds", type=int, default=2); a.add_argument("--steps", default="")
a = a.parse_args()
home = tempfile.mkdtemp(prefix="changes_speed")
MAKE = f"""select i as id, i * 7919 % 1000003 as k, (i % 100000)::decimal(15,2) / 100 as price, i * 0.37 as d,
    'customer ' || (i * 31 % 5000000) as name, case when i % 7 = 0 then null else 'note ' || i % 1000 end as note, date '2020-01-01' + (i % 900)::int as day
    from range({a.rows}) t(i)"""
STEPS = [
    ("update, every row", "update t set price = price + 1, note = 'new'"),
    ("update, 60%", "update t set price = price + 1 where k % 10 < 6"),
    ("update, 1%", "update t set price = price + 1 where k % 100 = 6"),
    ("update from, every row", "update t set price = s.p from s where t.id = s.id"),
    ("merge, 90% and 10% new", "merge into t using s2 on t.id = s2.id when matched then update set price = s2.p when not matched then insert (id, price, name) values (s2.id, s2.p, 'new')"),
    ("merge, 8% by a computed key", "merge into t using (select id * (case when id % 2 = 0 then 1 else -1 end) as j, p from s where id % 25 < 2) u on t.id = u.j when matched then update set price = u.p when not matched then insert (id, price) values (u.j, u.p)"),
    ("merge, delete and update", "merge into t using s on t.id = s.id when matched and t.k % 2 = 0 then delete when matched then update set price = s.p, name = 'x' || t.name"),
    ("delete, 60%", "delete from t where k % 10 < 6"),
]
CHECK = "select count(*), count(distinct id), sum(id), sum(k), sum(round(price * 100)::bigint), sum(length(name)), sum(length(note)), count(note), count(day), min(d), max(d) from t"


def run(ice, sql, *more):
    p = subprocess.Popen([ice, "--no-init", "--folder", home, "--temp", home, *more, sql], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    start = time.time()
    out = p.stdout.read()
    _, code, u = os.wait4(p.pid, 0)
    if code: raise RuntimeError(f"{sql[:60]}: {out.strip()[-400:]}")
    return time.time() - start, u.ru_maxrss / 1e6, [x for x in out.splitlines() if "time_us" not in x]


bad = 0
try:
    run(a.builds[0], f"create table s as select i as id, (i % 1000)::decimal(15,2) as p from range({a.rows}) t(i)")
    run(a.builds[0], f"create table s2 as select i as id, (i % 1000)::decimal(15,2) as p from range({a.rows // 10}, {a.rows + a.rows // 10}) t(i)")
    print(f"{a.rows} rows, --memory {a.memory}\n{'':28}" + "".join(f"{os.path.basename(b):>14} s  peak GB" for b in a.builds))
    for what, sql in [x for x in STEPS if a.steps in x[0]]:
        best, answers = {}, set()
        for _ in range(a.rounds):
            for b in a.builds:
                run(a.builds[0], f"create or replace table t as {MAKE}")
                try:
                    took, peak, _ = run(b, sql, "--memory", str(a.memory))
                except RuntimeError as e:
                    print(e); bad += 1; continue
                best[b] = min(best.get(b, (took, peak)), (took, peak))
                answers.add(tuple(run(a.builds[0], CHECK)[2]))
                shutil.rmtree(f"{home}/t")
        print(f"{what:28}" + "".join(f"{best[b][0]:14.2f} {best[b][1]:10.2f}" if b in best else f"{'failed':>25}" for b in a.builds) + ("" if len(answers) == 1 else f"  DIFFERENT {answers}"), flush=True)
        bad += len(answers) > 1
finally:
    shutil.rmtree(home)
sys.exit(bad > 0)
