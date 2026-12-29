"""Differential random tests for IDENTIFIER(...) and EXECUTE IMMEDIATE:
generates random DDL/DML/query sequences, runs each written plainly vs using IDENTIFIER(...) and
EXECUTE IMMEDIATE on equal lakes, and compares rows, counts, error outcomes (ignoring positions),
and resulting tables/views/schemas afterwards.

Usage: python3 tests/syntax/dynamic.py ICEBLOOD [seed] [rounds]
"""
import json, os, random, re, subprocess, sys, tempfile

BIN = os.path.abspath(sys.argv[1])
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 1
ROUNDS = int(sys.argv[3]) if len(sys.argv) > 3 else 20

# Diverse valid SQL identifiers: simple, dotted, quoted, uppercase, spaces, non-ASCII, reserved words, attached :memory:
VALID_NAMES = [
    ("t1", "t1"),
    ("T_UP", "T_UP"),
    ('"Mixed Case"', '"Mixed Case"'),
    ('"with space"', '"with space"'),
    ('"dot.inside"', '"dot.inside"'),
    ('"has""quote"', '"has""quote"'),
    ('"select"', '"select"'),
    ('"café_Ü"', '"café_Ü"'),
    ("s1.t2", "s1.t2"),
    ('"S Space"."T Name"', '"S Space"."T Name"'),
    ("lab.main.t", "lab.main.t"),
    ('lab.main."Lab T"', 'lab.main."Lab T"'),
]

TEMP_NAMES = ["tmp_a", '"Tmp Space"', '"table"', '"tmp_Ü"']

INJECTION_TEXTS = [
    "a; DROP TABLE guard_b",
    "a (i) SELECT 1 --",
    "",
    "   ",
    "select",
    "a..b",
    "a.",
    "a b",
    "'quoted_single'",
]


def sql_str(s):
    return "'" + s.replace("'", "''") + "'"


def expr_for(R, text, var_name="dyn_name"):
    """Builds a random constant SQL expression that evaluates to `text`, with optional setup statements."""
    kind = R.choice(["lit", "concat", "getvar", "dollar", "func", "replace"])
    if kind == "lit" or len(text) < 2:
        return [], sql_str(text)
    if kind == "concat":
        k = R.randrange(1, len(text))
        return [], f"({sql_str(text[:k])} || {sql_str(text[k:])})"
    if kind == "getvar":
        return [f"SET VARIABLE {var_name} = {sql_str(text)}"], f"getvariable('{var_name}')"
    if kind == "dollar":
        return [f"SET VARIABLE {var_name} = {sql_str(text)}"], f"${var_name}"
    if kind == "func":
        if text == text.lower() and text.isascii():
            return [], f"lower({sql_str(text.upper())})"
        return [], f"trim(' ' || {sql_str(text)} || ' ')"
    return [], f"replace({sql_str('X' + text)}, 'X', '')"


def run_step(folder, env, sql):
    p = subprocess.run(
        [BIN, "--no-init", "--folder", folder, "--mode", "jsonlines", sql],
        env=env, capture_output=True, text=True, encoding="utf-8",
    )
    return p.returncode, p.stdout, p.stderr


def strip_pos(err, folder=""):
    s = err.strip()
    if folder:
        s = s.replace(folder, "<DIR>")
    s = re.sub(r"^\d+:\d+:\s*", "", s)
    s = re.sub(r"in this (?:statement|query)'s text, at \d+:\d+:\s*", "", s)
    return s


def parse_jsonlines(out):
    rows = []
    for line in out.splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def run_session(folder, stmts):
    """Runs a full session in one process (preserving temp tables, variables, attached :memory: db),
    returning per-statement (ok, rows_or_err) by running via a single script with markers is hard on errors,
    so we run step-by-step for persistent lakes and in-session for temp/attached tests."""
    env = {**os.environ}
    results = []
    for s in stmts:
        rc, out, err = run_step(folder, env, s)
        if rc == 0:
            results.append((True, parse_jsonlines(out)))
        else:
            results.append((False, strip_pos(err, folder)))
    return results


def snapshot_lake(folder):
    env = {**os.environ}
    rc, out, err = run_step(
        folder, env,
        "SELECT schema_name, table_name FROM duckdb_tables() ORDER BY 1, 2",
    )
    assert rc == 0, err
    tables = parse_jsonlines(out)
    snap = {"tables": tables, "rows": {}}
    for t in tables:
        sch, name = t["schema_name"], t["table_name"]
        qname = '"' + sch.replace('"', '""') + '"."' + name.replace('"', '""') + '"'
        rc2, out2, err2 = run_step(folder, env, f"SELECT * FROM {qname} ORDER BY ALL")
        assert rc2 == 0, (qname, err2)
        snap["rows"][f"{sch}.{name}"] = parse_jsonlines(out2)
    rc3, out3, err3 = run_step(folder, env, "SELECT schema_name, view_name FROM duckdb_views() ORDER BY 1, 2")
    assert rc3 == 0, err3
    snap["views"] = parse_jsonlines(out3)
    rc4, out4, err4 = run_step(folder, env, "SELECT schema_name FROM duckdb_schemas() WHERE NOT internal ORDER BY 1")
    assert rc4 == 0, err4
    snap["schemas"] = parse_jsonlines(out4)
    return snap


def make_persistent_sequence(R):
    """Generates paired (plain_sql, dyn_sql) statements over persistent schemas, tables, and views."""
    names = [
        "t1",
        "T_UP",
        '"Mixed Case"',
        '"with space"',
        '"dot.inside"',
        '"has""quote"',
        '"select"',
        '"café_Ü"',
        "s1.t2",
        '"S Space"."T Name"',
    ]
    pairs = []
    # Seed schemas and a guard table for injection checks.
    for setup in [
        "CREATE SCHEMA s1",
        'CREATE SCHEMA "S Space"',
        "CREATE TABLE guard_b (i INT)",
        "INSERT INTO guard_b VALUES (777)",
        "CREATE TABLE src_tbl (id INT, v VARCHAR)",
        "INSERT INTO src_tbl VALUES (1, 'one'), (2, 'two'), (3, 'three')",
    ]:
        pairs.append((setup, setup))

    created = set()
    views = set()
    for step in range(25):
        target = R.choice(names)
        setup, id_expr = expr_for(R, target, f"v{step}")
        use_exec_imm = R.random() < 0.45
        op = R.choice(["create", "insert", "select", "update", "delete", "merge", "truncate", "alter", "comment", "view", "drop"])

        if op == "create":
            plain = f"CREATE TABLE {target} (id INT, v VARCHAR)"
            dyn_body = f"CREATE TABLE IDENTIFIER({id_expr}) (id INT, v VARCHAR)"
            created.add(target)
        elif op == "insert":
            val_id = R.randrange(1, 6)
            val_s = f"v{step}_{val_id}"
            plain = f"INSERT INTO {target} VALUES ({val_id}, '{val_s}')"
            if use_exec_imm and R.random() < 0.6:
                if R.random() < 0.5:
                    dyn_body = f"EXECUTE IMMEDIATE {sql_str(f'INSERT INTO {target} VALUES (?, ?)')} USING {val_id}, {sql_str(val_s)}"
                else:
                    dyn_body = f"EXECUTE IMMEDIATE {sql_str(f'INSERT INTO {target} VALUES ($a, $b)')} USING {val_id} AS a, {sql_str(val_s)} AS b"
                use_exec_imm = False
            else:
                dyn_body = f"INSERT INTO IDENTIFIER({id_expr}) VALUES ({val_id}, '{val_s}')"
        elif op == "select":
            plain = f"SELECT id, v FROM {target} ORDER BY id, v"
            dyn_body = f"SELECT id, v FROM IDENTIFIER({id_expr}) ORDER BY id, v"
        elif op == "update":
            val_id = R.randrange(1, 6)
            plain = f"UPDATE {target} SET v = 'u{step}' WHERE id = {val_id}"
            dyn_body = f"UPDATE IDENTIFIER({id_expr}) SET v = 'u{step}' WHERE id = {val_id}"
        elif op == "delete":
            val_id = R.randrange(1, 6)
            plain = f"DELETE FROM {target} WHERE id = {val_id}"
            dyn_body = f"DELETE FROM IDENTIFIER({id_expr}) WHERE id = {val_id}"
        elif op == "merge":
            plain = f"MERGE INTO {target} t USING src_tbl s ON t.id = s.id WHEN MATCHED THEN UPDATE SET v = s.v WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.v)"
            dyn_body = f"MERGE INTO IDENTIFIER({id_expr}) t USING IDENTIFIER('src_tbl') s ON t.id = s.id WHEN MATCHED THEN UPDATE SET v = s.v WHEN NOT MATCHED THEN INSERT VALUES (s.id, s.v)"
        elif op == "truncate":
            plain = f"TRUNCATE {target}"
            dyn_body = f"TRUNCATE IDENTIFIER({id_expr})"
        elif op == "alter":
            plain = f"ALTER TABLE {target} SET TBLPROPERTIES ('k{step}' = 'v{step}')"
            dyn_body = f"ALTER TABLE IDENTIFIER({id_expr}) SET TBLPROPERTIES ('k{step}' = 'v{step}')"
        elif op == "comment":
            plain = f"COMMENT ON TABLE {target} IS 'note {step}'"
            dyn_body = f"COMMENT ON TABLE IDENTIFIER({id_expr}) IS 'note {step}'"
        elif op == "view":
            vname = f"v_{step % 3}"
            vsetup, vexpr = expr_for(R, vname, f"vn{step}")
            setup = setup + vsetup
            if vname in views and R.random() < 0.5:
                plain = f"DROP VIEW {vname}"
                dyn_body = f"DROP VIEW IDENTIFIER({vexpr})"
                views.discard(vname)
            else:
                plain = f"CREATE OR REPLACE VIEW {vname} AS SELECT count(*) AS c FROM src_tbl"
                dyn_body = f"CREATE OR REPLACE VIEW IDENTIFIER({vexpr}) AS SELECT count(*) AS c FROM IDENTIFIER('src_tbl')"
                views.add(vname)
        else:
            plain = f"DROP TABLE {target}"
            dyn_body = f"DROP TABLE IDENTIFIER({id_expr})"
            created.discard(target)

        if use_exec_imm:
            # Wrap either the plain or IDENTIFIER statement in EXECUTE IMMEDIATE.
            inner = plain if R.random() < 0.5 else dyn_body
            isetup, iexpr = expr_for(R, inner, f"ei{step}")
            setup = setup + isetup
            dyn_sql = "; ".join(setup + [f"EXECUTE IMMEDIATE {iexpr}"])
        else:
            dyn_sql = "; ".join(setup + [dyn_body])
        pairs.append((plain, dyn_sql))

    return pairs


def test_in_session_features():
    """Tests temp tables, attached :memory: database `lab.main.t`, ordinary `identifier` table/columns,
    prepared statements with IDENTIFIER, `EXECUTE immediate`, and SQL-injection rejection in a single session."""
    with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
        env = {**os.environ}
        plain_script = """
ATTACH ':memory:' AS lab;
CREATE TABLE lab.main.t (id INT, name VARCHAR);
INSERT INTO lab.main.t VALUES (1, 'one');
INSERT INTO lab.main.t VALUES (2, 'two');
UPDATE lab.main.t SET name = 'TWO' WHERE id = 2;
CREATE TEMP TABLE tmp_x (k INT);
INSERT INTO tmp_x VALUES (10), (20);
DELETE FROM tmp_x WHERE k = 10;
CREATE TEMP TABLE "Tmp Space" (k INT);
INSERT INTO "Tmp Space" VALUES (42);
CREATE TABLE identifier (a INT, b INT);
INSERT INTO identifier (a, b) VALUES (1, 2);
INSERT INTO identifier (a) VALUES (3);
CREATE VIEW v_read AS SELECT * FROM query_table('lab.main.t');
SELECT * FROM lab.main.t ORDER BY id;
SELECT * FROM tmp_x ORDER BY k;
SELECT * FROM "Tmp Space";
SELECT * FROM identifier ORDER BY a;
SELECT * FROM v_read ORDER BY id;
"""
        dyn_script = """
ATTACH ':memory:' AS lab;
SET VARIABLE tlab = 'lab.main.t';
CREATE TABLE IDENTIFIER($tlab) (id INT, name VARCHAR);
EXECUTE IMMEDIATE 'INSERT INTO IDENTIFIER($t) VALUES ($a, $b)' USING 'lab.main.t' AS t, 1 AS a, 'one' AS b;
PREPARE add_row AS INSERT INTO IDENTIFIER($1) VALUES ($2, $3);
EXECUTE add_row('lab.main.t', 2, 'two');
UPDATE IDENTIFIER(getvariable('tlab')) SET name = 'TWO' WHERE id = 2;
CREATE TEMP TABLE IDENTIFIER('tmp_' || 'x') (k INT);
INSERT INTO IDENTIFIER('tmp_x') VALUES (10), (20);
DELETE FROM IDENTIFIER('tmp_x') WHERE k = 10;
CREATE TEMP TABLE IDENTIFIER('"Tmp Space"') (k INT);
EXECUTE IMMEDIATE 'INSERT INTO IDENTIFIER(?) VALUES (?)' USING '"Tmp Space"', 42;
CREATE TABLE identifier (a INT, b INT);
INSERT INTO identifier (a, b) VALUES (1, 2);
INSERT INTO identifier (a) VALUES (3);
CREATE VIEW v_read AS SELECT * FROM IDENTIFIER('lab.main.t');
SELECT * FROM IDENTIFIER($tlab) ORDER BY id;
SELECT * FROM IDENTIFIER('tmp_x') ORDER BY k;
SELECT * FROM IDENTIFIER('"Tmp Space"');
SELECT * FROM identifier ORDER BY a;
SELECT * FROM v_read ORDER BY id;
"""
        rc1, out1, err1 = run_step(d1, env, plain_script)
        rc2, out2, err2 = run_step(d2, env, dyn_script)
        assert rc1 == 0 and rc2 == 0, (rc1, err1, rc2, err2)
        assert parse_jsonlines(out1) == parse_jsonlines(out2), (out1, out2)

        # Injection strings must ALWAYS fail and never affect guard_b.
        rc_g, _, err_g = run_step(d1, env, "CREATE TABLE guard_b (i INT); INSERT INTO guard_b VALUES (99)")
        assert rc_g == 0, err_g
        for bad in INJECTION_TEXTS:
            for stmt in [
                f"INSERT INTO IDENTIFIER({sql_str(bad)}) VALUES (1)",
                f"CREATE TABLE IDENTIFIER({sql_str(bad)}) (i INT)",
                f"DROP TABLE IDENTIFIER({sql_str(bad)})",
                f"UPDATE IDENTIFIER({sql_str(bad)}) SET i = 1",
                f"DELETE FROM IDENTIFIER({sql_str(bad)})",
                f"SELECT * FROM IDENTIFIER({sql_str(bad)})",
            ]:
                rc, _, _ = run_step(d1, env, stmt)
                assert rc != 0, f"expected failure for injection statement: {stmt}"
        rc_chk, out_chk, _ = run_step(d1, env, "SELECT i FROM guard_b")
        assert rc_chk == 0 and parse_jsonlines(out_chk) == [{"i": 99}], out_chk


def main():
    test_in_session_features()
    for r in range(ROUNDS):
        R = random.Random(SEED + r)
        pairs = make_persistent_sequence(R)
        with tempfile.TemporaryDirectory() as d_plain, tempfile.TemporaryDirectory() as d_dyn:
            plain_stmts = [p for p, _ in pairs]
            dyn_stmts = [d for _, d in pairs]
            res_plain = run_session(d_plain, plain_stmts)
            res_dyn = run_session(d_dyn, dyn_stmts)
            for idx, ((ok1, v1), (ok2, v2)) in enumerate(zip(res_plain, res_dyn)):
                if ok1 != ok2:
                    print(f"FAIL round {r} step {idx}: ok mismatch ({ok1} vs {ok2})\n  plain: {plain_stmts[idx]}\n    -> {v1}\n  dyn:   {dyn_stmts[idx]}\n    -> {v2}")
                    sys.exit(1)
                if v1 != v2:
                    kind = "row" if ok1 else "error"
                    print(f"FAIL round {r} step {idx}: {kind} mismatch\n  plain: {plain_stmts[idx]}\n    -> {v1}\n  dyn:   {dyn_stmts[idx]}\n    -> {v2}")
                    sys.exit(1)
            snap1 = snapshot_lake(d_plain)
            snap2 = snapshot_lake(d_dyn)
            if snap1 != snap2:
                print(f"FAIL round {r}: final lake state differs!\n  plain: {snap1}\n  dyn:   {snap2}")
                sys.exit(1)
    print(f"dynamic: {ROUNDS} rounds + in-session + injection checks passed")


if __name__ == "__main__":
    main()
