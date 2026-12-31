#!/usr/bin/env python3
"""Random materialized view queries refreshed incrementally and compared against the live query.

Usage: incremental_queries.py BIN SEED N
Generates N seeds of random tables (v2, v3, CoW, partitioned), random view definitions (joins,
outer joins, unions, subqueries, unnest, CTE joins, distinct, aggregates, rollups, windows with
expressions in PARTITION BY, nested views), and random DML/compaction/truncation sequences.
Treats -0.0 and 0.0 as equal because group representatives are arbitrary in the live query.
Exits 1 on any result mismatch, unexpected refresh error, or auto-mode error fallback.
"""
import collections
import csv
import io
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile


def go(bin_path, folder, sql, ok=False):
    p = subprocess.run([bin_path, "--no-init", "--folder", folder, sql], capture_output=True, text=True)
    if p.returncode and not ok:
        return None, p.stderr.strip()[:400]
    rows = [tuple("0.0" if x == "-0.0" else x for x in r) for r in csv.reader(io.StringIO(p.stdout)) if r]
    return rows, p.stderr


def main():
    if len(sys.argv) < 4:
        print("usage: incremental_queries.py BIN SEED N", file=sys.stderr)
        sys.exit(2)
    bin_path, seed, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    base_tmp = os.environ.get("ICEBLOOD_TESTS") or None
    stat = collections.Counter()
    why = collections.Counter()
    bad = 0

    for s in range(seed, seed + n):
        rng = random.Random(s)
        c = rng.choice
        folder = tempfile.mkdtemp(prefix=f"ivmq-{s}-", dir=base_tmp)
        try:
            def row(i):
                nul = lambda x: "NULL" if rng.random() < 0.12 else x
                return (
                    f"({i},{nul(rng.randint(0, 6))},{nul(rng.randint(-50, 50))},"
                    f"{nul(str(rng.randint(-999, 999) / 100) + '::decimal(9,2)')},"
                    f"{nul(c(['0.0', '-0.0', '1.5', '2.25', '-3.75', '1e3']) + '::double')},"
                    f"{nul(repr(c(['a', 'B', 'b', '', 'zz', 'ä'])))},"
                    f"{nul(f'DATE {chr(39)}2024-0{rng.randint(1, 3)}-1{rng.randint(0, 9)}{chr(39)}')},"
                    f"{nul('[' + ','.join(str(rng.randint(0, 3)) for _ in range(rng.randint(0, 3))) + ']::int[]')})"
                )

            def make_tab(t):
                wp = c([
                    "",
                    "",
                    "with ('format-version'='2')",
                    "with ('format-version'='3')",
                    "with ('write.delete.mode'='copy-on-write','write.update.mode'='copy-on-write','write.merge.mode'='copy-on-write')",
                ])
                o, e = go(bin_path, folder, f"create table {t}(id bigint,k int,v int,d decimal(9,2),f double,s varchar,dt date,l int[]) {wp}")
                assert o is not None, e
                o2, e2 = go(bin_path, folder, f"insert into {t} values " + ",".join(row(i) for i in range(c([1, 20, 60]))))
                assert o2 is not None, e2

            for t in "abc":
                make_tab(t)
            if rng.random() < 0.4:
                go(bin_path, folder, f"alter table a set partitioned by ({c(['k', 'month(dt)', 'bucket(3,id)'])})")

            def agg(t):
                return c([
                    "count(*)",
                    f"count({t}.v)",
                    f"sum({t}.v)",
                    f"sum({t}.d)",
                    f"avg({t}.v)",
                    f"avg({t}.d)",
                    f"min({t}.s)",
                    f"max({t}.dt)",
                    f"min({t}.v)",
                    f"max({t}.d)",
                    f"sum({t}.v) filter ({t}.k>2)",
                    f"count(distinct {t}.s)",
                    f"bool_or({t}.v>10)",
                    f"sum({t}.v)+count(*)",
                    f"round(avg({t}.d),2)",
                    f"coalesce(max({t}.v),0)",
                    f"list(distinct {t}.k order by {t}.k)",
                    f"median({t}.v)",
                    f"sum(distinct {t}.v)",
                    f"min({t}.id) filter ({t}.v is null)",
                    f"string_agg({t}.s,',' order by {t}.id,{t}.s)",
                    f"case when sum({t}.v)>0 then 'p' else 'n' end",
                    f"arg_max({t}.id,{t}.id)",
                    f"stddev({t}.v)>3",
                    f"sum({t}.v*2-1)",
                    f"max(length({t}.s))",
                    f"mode({t}.k) is null",
                    f"min({t}.f)=0",
                ])

            def frm():
                x = rng.random()
                on = c(["x.k=y.k", "x.id=y.id", "x.k=y.k and x.v>y.v", "x.s=y.s", "x.k is not distinct from y.k"])
                t1, t2, t3 = c("abc"), c("abc"), c("abc")
                if x < 0.22:
                    return t1 + " x"
                if x < 0.36:
                    return f"{t1} x join {t2} y on {on}"
                if x < 0.44:
                    return f"{t1} x join {t2} y on {on} join {t3} z on z.id=x.id"
                if x < 0.58:
                    return f"{t1} x left join {t2} y on {on}"
                if x < 0.66:
                    return f"{t1} x right join {t2} y on {on}"
                if x < 0.72:
                    if rng.random() < 0.5:
                        return f"({t1} x left join {t2} y on {on}) left join {t3} z on y.k=z.k"
                    return f"{t1} x left join ({t2} y left join {t3} z on y.k=z.k) on {on}"
                if x < 0.79:
                    return f"(select * from {t1} union all select * from {t2}) x"
                if x < 0.88:
                    pred = c([
                        "v>0",
                        "k in (1,2,3)",
                        "s is not null",
                        f"exists(select 1 from {t2} q where q.k={t1}.k)",
                        f"exists(select 1 from {t2} q where q.k={t1}.k and q.v<{t1}.v)",
                        f"k in (select k from {t2} where v>20)",
                        f"not exists(select 1 from {t2} q where q.id={t1}.id)",
                        f"v>10 or exists(select 1 from {t2} q where q.k={t1}.k)",
                        f"id not in (select id from {t2})",
                    ])
                    return f"(select * from {t1} where {pred}) x"
                if x < 0.92:
                    return f"(select *,unnest(l) u from {t1}) x"
                if x < 0.95:
                    return f"(with w as (select * from {t1} where v>-20) select w.* from w join w w2 on w.id=w2.id) x"
                if x < 0.98:
                    return f"(select distinct * exclude(id),k id from {t1}) x"
                return f"{t1} x, {t2} y"

            def make_query():
                f = frm()
                wh = c(["", "", "", " where x.v>-10", " where x.k<>3 or x.k is null", " where x.dt>=date '2024-02-01'", " where false"])
                y = rng.random()
                al = "xy" if " y" in f else "x"
                key_pool = [
                    "x.k", "x.s", "x.dt", "date_trunc('month',x.dt)", "x.k%2", "x.id%5", "x.d", "x.f", "coalesce(x.k,-1)", "lower(x.s)",
                ]
                if " y" in f:
                    key_pool += ["y.k", "y.s", "y.dt", "coalesce(y.k,-1)", "y.k%2"]
                keys = [c(key_pool) for _ in range(c([1, 1, 2]))]
                if y < 0.5:
                    it = [agg(c(al)) for _ in range(rng.randint(1, 4))]
                    vis = keys if rng.random() < 0.8 else keys[:-1]
                    gb = c([", ".join(keys)] * 5 + ["rollup(" + ",".join(keys) + ")"])
                    hv = c(["", "", "", "", " having count(*)>2", " having sum(x.v)>0"])
                    return "select " + ",".join(f"{e} c{i}" for i, e in enumerate(vis + it)) + f" from {f}{wh} group by {gb}{hv}"
                if y < 0.6:
                    return "select " + ",".join(f"{agg(c(al))} c{i}" for i in range(rng.randint(1, 4))) + f" from {f}{wh}"
                if y < 0.85:
                    e = [
                        c([
                            "x.id", "x.k", "x.v", "x.d", "x.f", "x.s", "x.dt", "x.l",
                            "x.v*2", "upper(x.s)", "x.v+x.k", "{a:x.k,b:x.s}", "x.v::varchar", "x.d/3",
                            f"{al[-1]}.v", f"{al[-1]}.s",
                        ])
                        for _ in range(rng.randint(1, 5))
                    ]
                    return f"select {c(['', '', '', 'distinct '])}" + ",".join(f"{x} c{i}" for i, x in enumerate(e)) + f" from {f}{wh}"
                if y < 0.95:
                    # Include PARTITION BY expressions (`keys[0]`) as well as plain columns.
                    w = f"partition by {keys[0]}"
                    w2 = c(["count(*)", "max(x.d)", "rank()"])
                    ord_c = c([" order by x.id", " order by x.v"])
                    return f"select x.id c0,{keys[0]} c1,sum(x.v) over ({w}) c2,{w2} over ({w}{ord_c}) c3 from {f}{wh}"
                if y < 0.975:
                    return f"select x.k c0,x.s c1,sum(count(*)) over (partition by x.k) c2,rank() over (partition by x.k order by count(*)) c3 from {f}{wh} group by x.k,x.s"
                t1 = c("abc")
                return f"select k c0,count(*) c1 from (select k,s,count(*) n from {t1} group by k,s) group by k"

            vs = []
            for i in range(6):
                t = make_query()
                o, e = go(bin_path, folder, f"create materialized view m{i} as {t}")
                if o is None:
                    stat["create fails"] += 1
                    why["CREATE " + e[:90]] += 1
                else:
                    vs.append((i, t))
            if vs and rng.random() < 0.5:
                i0 = vs[0][0]
                t = f"select c0,count(*) n from m{i0} group by c0"
                o, e = go(bin_path, folder, f"create materialized view m9 as {t}")
                if o is not None:
                    vs.append((9, t))

            nid = 100
            hist = []
            for step in range(5):
                for _ in range(rng.randint(1, 3)):
                    t = c("abc")
                    x = rng.random()
                    p = c(["k=2", "v<-20", "id%7=3", "s='b'", "k is null", "id<10", "v>45"])
                    if x < 0.4:
                        z = c([1, 3, 25])
                        st = f"insert into {t} values " + ",".join(
                            row(nid + j) if rng.random() < 0.8 else row(rng.randint(0, 30)) for j in range(z)
                        )
                        nid += z
                    elif x < 0.6:
                        st = f"delete from {t} where {p}"
                    elif x < 0.8:
                        upd = c(["v=v+1", "k=(k+1)%7", "s='q'", "d=-d", "f=-f", "dt=dt+20", "id=id"])
                        st = f"update {t} set {upd} where {p}"
                    elif x < 0.87:
                        st = (
                            f"merge into {t} using (select distinct on(id) * from {c('abc')} where id is not null) q "
                            f"on {t}.id=q.id when matched and q.k=1 then delete when matched then update set v=q.v when not matched then insert *"
                        )
                    elif x < 0.91:
                        st = f"insert into {t} select * from {t} where {p}"
                    elif x < 0.94:
                        st = f"call system.rewrite_data_files('{t}')"
                    elif x < 0.96:
                        st = f"truncate {t}"
                    else:
                        st = f"delete from {t} where id in (select id from {c('abc')} where v>0)"
                    o, e = go(bin_path, folder, st)
                    hist.append(st[:200] + ("" if o is not None else " FAILS " + e[:80]))
                    if o is None:
                        why["DML " + e[:80]] += 1

                for i, t in vs:
                    if rng.random() < 0.25:
                        continue
                    mode_kw = c(["", " incremental", " incremental"])
                    o, e = go(bin_path, folder, f"refresh materialized view m{i}{mode_kw}")
                    if o is None:
                        stat["refuse"] += 1
                        why[re.sub(r"\d+", "N", e)[-110:]] += 1
                        if "ncremental" not in e:
                            bad += 1
                            print("FAIL REFRESH ERR", s, i, t, e, flush=True)
                        o, e = go(bin_path, folder, f"refresh materialized view m{i}")
                        if o is None:
                            bad += 1
                            print("FAIL AUTO REFRESH ERR", s, i, t, e, flush=True)
                        elif len(o) > 1 and o[1][0] == "full" and o[1][1].startswith("incremental refresh failed:"):
                            bad += 1
                            print("FAIL INC ERROR FALLBACK", s, i, t, o[1], flush=True)
                    else:
                        stat[o[1][0]] += 1
                        if o[1][0] == "full":
                            why[re.sub(r"\d+", "N", o[1][1])] += 1
                            if o[1][1].startswith("incremental refresh failed:"):
                                bad += 1
                                print("FAIL INC ERROR FALLBACK", s, i, t, o[1], flush=True)

                    ex, e = go(bin_path, folder, f"explain select * from m{i}")
                    if ex is None or "storage table" not in str(ex) + str(e):
                        stat["not storage"] += 1
                        bad += 1
                        print("FAIL NOSTORE", s, i, t, (str(ex) + e)[:300], flush=True)

                    a, ea = go(bin_path, folder, f"select * from m{i}")
                    b, eb = go(bin_path, folder, t)
                    got_a = a and (a[0], sorted(a[1:]))
                    got_b = b and (b[0], sorted(b[1:]))
                    if got_a != got_b:
                        bad += 1
                        d1 = collections.Counter(a[1:]) - collections.Counter(b[1:]) if a and b else ea
                        d2 = collections.Counter(b[1:]) - collections.Counter(a[1:]) if a and b else eb
                        print(
                            "BAD", s, step, i, o and o[1],
                            "\n ", t,
                            "\n  stored-live", str(d1)[:300],
                            "\n  live-stored", str(d2)[:300],
                            "\n  ", hist[-6:],
                            flush=True,
                        )
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    print(seed, n, "bad", bad, dict(stat))
    for k, v in why.most_common(25):
        print("  ", v, k)
    if bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
