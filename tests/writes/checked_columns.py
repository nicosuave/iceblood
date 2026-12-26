"""CHECK and RETURNING on columns with collations and declared types, against DuckDB:

    checked_columns.py ICEBLOOD SEED [TABLES]

Each table has random CHECKs, some of them added after its rows. A statement must be refused if a CHECK is false in DuckDB for one of the rows it
leaves, and otherwise return what the same expressions give in DuckDB, as must a query of the table. 110 tables take about a minute.
"""

import os
import pathlib
import random
import sys
import tempfile
from collections import Counter

import duckdb

os.environ["ICEBLOOD_BINARY"] = os.path.abspath(sys.argv[1])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "python" / "src"))
import iceblood  # noqa: E402

R = random.Random(int(sys.argv[2]))
N = int(sys.argv[3]) if len(sys.argv) > 3 else 110
TYPES = {
    "varchar": (
        ["'a'", "'A'", "'á'", "'b'", "'BAD'", "''", "'zz'"],
        [
            "{c} <> 'bad'",
            "{c} < 'B'",
            "{c} in ('a','BAD')",
            "{c} like 'a%'",
            "length({c})<3",
            "{c} between 'A' and 'a'",
            "upper({c})={c}",
            "{c} = any(['A','q'])",
            "case {c} when 'a' then false else true end",
            "starts_with({c},'a')",
            "nullif({c},'A') is not null",
            "greatest({c},'b')='B'",
        ],
    ),
    "smallint": (["1", "-5", "3000"], ["{c}+1::smallint > 0", "typeof({c})='SMALLINT'", "{c}*2 < 100"]),
    "utinyint": (["1", "255"], ["{c} < 200", "typeof({c}+1)='INTEGER'"]),
    "interval": (["interval '1 day'", "interval '25 hours'", "interval '1 month'"], ["{c} < interval '2 days'", "{c} = interval '24 hours'"]),
    "hugeint": (["1", "99999999999999999999999999999999999999"], ["{c}<5", "{c}%2=1"]),
    "time_ns": (["'10:00:00.123456789'"], ["{c} > '09:00:00'::time_ns"]),
    "bit": (["'01'", "'1'"], ["bit_count({c})=1", "{c}>'01'::bit"]),
    "enum('z','a','m')": (["'z'", "'a'", "'m'"], ["{c} > 'z'", "{c} <> 'a'", "{c}='m'"]),
    "integer": (["1", "2147483647", "-3"], ["{c}>0", "typeof({c})='INTEGER'"]),
    "float": (["1.1", "0.5"], ["{c}=1.1::float", "{c}::double < 1.1"]),
    "decimal(9,2)": (["1.10", "2"], ["{c}<1.5"]),
    "struct(p smallint, q varchar)": (["{'p':1,'q':'A'}", "{'p':9,'q':null}"], ["{c}.p<5", "{c}.q='a'", "typeof({c}.p)='SMALLINT'", "{c} = {{'p':1::smallint,'q':'A'}}"]),
    "interval[]": (["[interval '1 day']", "[]"], ["len({c})>0", "{c}[1]<interval '2 days'"]),
    "union(n int, t varchar)": (["union_value(n:=1)", "union_value(t:='A')"], ["{c}.n=1", "union_tag({c})='n'"]),
    "json": (["'{\"k\":1}'", "'[1]'"], ["{c}->>'k'='1'", "json_type({c})='OBJECT'"]),
    "tinyint[]": (["[1,2]"], ["typeof({c})='TINYINT[]'", "{c}[1]=1"]),
}
st = Counter()
bad = 0
for n in range(N):
    d = tempfile.mkdtemp()
    ours = iceblood.connect(folder=d, init=False, workers=2)
    duck = duckdb.connect()
    duck.execute("set threads=1")
    if R.random() < 0.3:
        s = "set default_collation='nocase'"
        ours.execute(s)
        duck.execute(s)
    ts = [R.choice(list(TYPES) + ["varchar"] * 6) for _ in range(3)]
    cols = [(f"c{i}", t, R.choice(["", " collate nocase", " collate noaccent", " collate nocase.noaccent"]) if t == "varchar" else "") for i, t in enumerate(ts)]
    ck = []
    for c, t, _ in cols:
        if R.random() < 0.6:
            ck.append(R.choice(TYPES[t][1]).format(c=c))
    if len(ck) > 1 and R.random() < 0.3:
        ck = [f"({ck[0]}) or ({ck[1]})"] + ck[2:]
    spec = ", ".join(f"{c} {t}{k}" for c, t, k in cols)
    late = R.random() < 0.3
    mk = f"create table t (k int, {spec}{''.join(f', check ({x})' for x in ck) if not late else ''}) with ('write.update.mode'='{R.choice(['copy-on-write', 'merge-on-read'])}')"
    hist = [mk]
    try:
        duck.execute(f"create table t (k int, {spec})")
        [duck.execute(f"select {x} from t") for x in ck]
    except duckdb.Error as e:
        st["duck no"] += 1
        continue
    try:
        ours.execute(mk)
    except iceblood.Error as e:
        print("CREATE", mk, str(e)[:200])
        st["create refused"] += 1
        continue
    val = lambda t: "null" if R.random() < 0.15 else R.choice(TYPES[t][0])
    exprs = [R.choice(TYPES[t][1]).format(c=c) for c, t, _ in cols]
    try:
        [duck.execute(f"select {x} from t") for x in exprs]
    except duckdb.Error:
        exprs = ["1"]
    ret = ", ".join(["k"] + [f"({e})::varchar" for e in exprs] + [f"typeof({c})" for c, _, _ in cols] + [f"{c}::varchar" for c, _, _ in cols])

    def bad_rows():
        return any(duck.execute(f"select count(*) from t where not ({x})").fetchone()[0] for x in ck)

    k = 0
    for step in range(10):
        a = R.random()
        c, t, _ = R.choice(cols)
        if a < 0.4 or k == 0:
            rows = [f"({k + i}, {', '.join(val(t) for _, t, _ in cols)})" for i in range(R.randint(1, 2))]
            k += len(rows)
            q = f"insert into t values {', '.join(rows)}"
            if R.random() < 0.4:
                q = f"insert into t select v.k, {', '.join(f'v.{c}::{t}' for c, t, _ in cols)} from (values {', '.join(rows)}) v(k, {', '.join(c for c, _, _ in cols)})"
        elif a < 0.7:
            q = f"update t set {c}={val(t)} where k%3={R.randrange(3)}"
        elif a < 0.85:
            q = f"merge into t using (select {R.randrange(k + 1)} as k, {val(t)}::{t} as x) s on t.k=s.k when matched then update set {c}=s.x when not matched then insert (k,{c}) values (s.k,s.x)"
            k += 1
        else:
            q = f"delete from t where k={R.randrange(k)}"
        q += f" returning {ret}"
        hist.append(q)
        duck.execute("begin")
        try:
            w = sorted(map(repr, duck.execute(q).fetchall()))
        except duckdb.Error as e:
            duck.execute("rollback")
            st["duck err"] += 1
            hist.pop()
            continue
        broke = (not late) and bad_rows()
        try:
            g = sorted(map(repr, ours.execute(q).fetchall()))
        except iceblood.Error as e:
            g = str(e)
        if broke:
            duck.execute("rollback")
            st["refused"] += 1
            if isinstance(g, list) or "CHECK" not in g:
                bad += 1
                print("NOT REFUSED", hist, g)
                break
        else:
            duck.execute("commit")
            st["ok"] += 1
            if g != w:
                bad += 1
                print("DIFF", hist, "\n ours", g, "\n duck", w)
                break
            sel = sorted(map(repr, ours.execute(f"select {ret} from t").fetchall()))
            dw = sorted(map(repr, duck.execute(f"select {ret} from t").fetchall()))
            if sel != dw:
                bad += 1
                print("SELECT DIFF", hist, "\n ours", sel, "\n duck", dw)
                break
    else:
        if late:
            for x in ck:
                want = duck.execute(f"select count(*) from t where not ({x})").fetchone()[0] > 0
                try:
                    ours.execute(f"alter table t add check ({x})")
                    g = False
                except iceblood.Error as e:
                    g = True
                    m = str(e)
                st["added"] += 1
                if g != want:
                    bad += 1
                    print("ADD", hist, x, want, m if g else "")
print(dict(st), "bad", bad)
sys.exit(bad > 0)
