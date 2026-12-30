#!/usr/bin/env python3
"""Multi-driver PostgreSQL wire compatibility suite:
1. psql (libpq 16)
2. psycopg3 (libpq 17+, STARTTLS + PG 17 sslnegotiation=direct + binary + pipeline + copy)
3. asyncpg (pure-Python binary Extended Protocol + prepared cache + cursors + copy + pool)
4. psycopg2 + SQLAlchemy 2.x (ORM/engine startup probes + reflection + tx)
5. node-postgres (`pg` via Node 22)
6. pgx/v5 (Go: CacheStatement + DescribeExec + SimpleProtocol + Batch + CopyFrom)
"""
import asyncio
import datetime
import decimal
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import uuid
import warnings

from wire import PgServer


def _require_or_skip(name: str):
    if os.environ.get("PGWIRE_REQUIRE_ALL_DRIVERS") == "1":
        raise RuntimeError(f"PGWIRE_REQUIRE_ALL_DRIVERS=1 but {name} is not installed")
    print(f"[SKIP] {name} not installed")


def run_psql(port: int, token: str):
    if not shutil.which("psql"):
        _require_or_skip("psql")
        return
    env = os.environ.copy()
    env["PGPASSWORD"] = token
    dsn = f"host=127.0.0.1 port={port} user=postgres dbname=iceblood sslmode=require channel_binding=require"
    r = subprocess.run(
        ["psql", dsn, "-X", "-v", "ON_ERROR_STOP=1", "-At", "-c", "SET application_name = 'psql-drv'; SHOW application_name;"],
        env=env, capture_output=True, text=True, timeout=15,
    )
    assert r.returncode == 0 and "psql-drv" in r.stdout, f"psql SET/SHOW failed: {r.stdout} {r.stderr}"

    subprocess.run(
        ["psql", dsn, "-X", "-v", "ON_ERROR_STOP=1", "-c", "CREATE OR REPLACE TABLE t_drv (id INT, name VARCHAR, amt DECIMAL(10, 2))"],
        env=env, check=True, capture_output=True, text=True, timeout=15,
    )
    subprocess.run(
        ["psql", dsn, "-X", "-v", "ON_ERROR_STOP=1", "-c", r"\copy t_drv FROM STDIN WITH (FORMAT csv)"],
        input="1,alpha,10.50\n2,beta,-3.25\n",
        env=env, check=True, capture_output=True, text=True, timeout=15,
    )
    out = subprocess.run(
        ["psql", dsn, "-X", "-v", "ON_ERROR_STOP=1", "-c", r"\copy (SELECT id, name, amt FROM t_drv ORDER BY id) TO STDOUT WITH (FORMAT csv, HEADER)"],
        env=env, check=True, capture_output=True, text=True, timeout=15,
    )
    assert out.stdout == "id,name,amt\n1,alpha,10.50\n2,beta,-3.25\n", f"psql \\copy out: {out.stdout!r}"

    # psql catalog meta-commands: \l, \dn, \dt, \dv, \d t_drv, \d v_drv
    subprocess.run(
        ["psql", dsn, "-X", "-v", "ON_ERROR_STOP=1", "-c", "CREATE OR REPLACE VIEW v_drv AS SELECT id, name FROM t_drv"],
        env=env, check=True, capture_output=True, text=True, timeout=15,
    )
    for meta, expect in [
        (r"\l", "UTF8"),
        (r"\dn", "main"),
        (r"\dt", "t_drv"),
        (r"\dv", "v_drv"),
        (r"\d t_drv", "amt"),
        (r"\d v_drv", "name"),
    ]:
        mr = subprocess.run(
            ["psql", dsn, "-X", "-v", "ON_ERROR_STOP=1", "-c", meta],
            env=env, capture_output=True, text=True, timeout=15,
        )
        assert mr.returncode == 0 and expect in mr.stdout, f"psql {meta} failed: rc={mr.returncode} out={mr.stdout!r} err={mr.stderr!r}"
    print("[OK] Driver 1/6: psql (libpq 16) STARTTLS + SCRAM-SHA-256-PLUS + \\copy + \\l/\\dn/\\dt/\\dv/\\d")


def run_psycopg3(port: int, token: str):
    import psycopg

    # STARTTLS + binary + pipeline + copy (text, CSV, and BINARY!)
    with psycopg.connect(
        host="127.0.0.1", port=port, user="postgres", password=token, dbname="iceblood",
        sslmode="require", channel_binding="require", autocommit=True,
    ) as conn:
        with conn.cursor(binary=True) as cur:
            cur.execute("SELECT id, name, amt FROM t_drv WHERE id = %s", (1,), prepare=True, binary=True)
            assert cur.fetchone() == (1, "alpha", decimal.Decimal("10.50"))
        with conn.pipeline():
            c1 = conn.execute("SELECT name FROM t_drv WHERE id = %s", (1,))
            c2 = conn.execute("SELECT name FROM t_drv WHERE id = %s", (2,))
            assert c1.fetchone() == ("alpha",)
            assert c2.fetchone() == ("beta",)
        with conn.cursor() as cur:
            with cur.copy("COPY t_drv FROM STDIN") as cp:
                cp.write_row((3, "gamma", decimal.Decimal("0.05")))
            lines = []
            with cur.copy("COPY (SELECT id, name FROM t_drv WHERE id = 3) TO STDOUT (FORMAT CSV)") as cp:
                for chunk in cp:
                    lines.append(bytes(chunk).decode())
            assert "".join(lines) == "3,gamma\n"
            # Binary COPY FROM STDIN via psycopg3 native binary writer + binary COPY TO STDOUT
            cur.execute("CREATE OR REPLACE TABLE t_psy_bin (id INT, name VARCHAR)")
            with cur.copy("COPY t_psy_bin FROM STDIN (FORMAT BINARY)") as cp:
                cp.set_types(["int4", "text"])
                cp.write_row((10, "bin_ten"))
                cp.write_row((20, None))
            assert cur.execute("SELECT id, name FROM t_psy_bin ORDER BY id").fetchall() == [(10, "bin_ten"), (20, None)]

    # PG 17 sslnegotiation=direct + explicit tx + 25P02 recovery
    with psycopg.connect(
        host="127.0.0.1", port=port, user="postgres", password=token, dbname="iceblood",
        sslmode="require", sslnegotiation="direct", channel_binding="require", autocommit=False,
    ) as conn:
        conn.execute("INSERT INTO t_drv VALUES (99, 'ghost', 0.00)")
        conn.rollback()
        try:
            conn.execute("SELECT * FROM missing_psycopg3_tbl")
            assert False
        except psycopg.Error:
            pass
        try:
            conn.execute("SELECT 1")
            assert False
        except psycopg.errors.InFailedSqlTransaction:
            pass
        conn.rollback()
        assert conn.execute("SELECT COUNT(*) FROM t_drv").fetchone() == (3,)
    print("[OK] Driver 2/6: psycopg3 (libpq 17+) STARTTLS + Direct TLS + binary + pipeline + binary copy + tx")


def run_asyncpg(port: int, token: str):
    import asyncpg

    async def go():
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        conn = await asyncpg.connect(
            host="127.0.0.1", port=port, user="postgres", password=token, database="iceblood", ssl=ctx,
        )
        try:
            # Prepared binary query + repeated execution (prepared statement caching)
            stmt = await conn.prepare("SELECT id, name, amt FROM t_drv WHERE id >= $1 ORDER BY id")
            rows = await stmt.fetch(1)
            assert [(r["id"], r["name"], r["amt"]) for r in rows] == [
                (1, "alpha", decimal.Decimal("10.50")),
                (2, "beta", decimal.Decimal("-3.25")),
                (3, "gamma", decimal.Decimal("0.05")),
            ], f"asyncpg rows: {rows}"

            # Rich binary round-trip: bool, int2/4/8, float4/8, numeric, date, timestamp, uuid, bytea
            u = uuid.UUID("11223344-5566-7788-99aa-bbccddeeff00")
            rec = await conn.fetchrow(
                "SELECT $1::bool AS b, $2::int2 AS s, $3::int8 AS big, $4::float8 AS f8, $5::date AS d, $6::timestamp AS ts, $7::uuid AS u, $8::bytea AS raw",
                True, -123, 9876543210, 2.718281828, datetime.date(2026, 4, 19),
                datetime.datetime(2026, 4, 19, 8, 9, 10, 123456), u, b"\x00\xff\xab",
            )
            assert rec["b"] is True and rec["s"] == -123 and rec["big"] == 9876543210
            assert abs(rec["f8"] - 2.718281828) < 1e-9
            assert rec["d"] == datetime.date(2026, 4, 19)
            assert rec["ts"] == datetime.datetime(2026, 4, 19, 8, 9, 10, 123456)
            assert rec["u"] == u and rec["raw"] == b"\x00\xff\xab"

            # 1D & 2D array binary decoding + type introspection (exercises asyncpg INTRO_LOOKUP_TYPES!)
            assert await conn.fetchval("SELECT [1, NULL, 3]::INT[]") == [1, None, 3]
            assert await conn.fetchval("SELECT [[1, 2], [3, NULL]]::INT[][]") == [[1, 2], [3, None]]
            assert await conn.fetchval("SELECT [['a', 'b'], ['c', NULL]]::VARCHAR[][]") == [["a", "b"], ["c", None]]
            assert await conn.fetchval("SELECT set_config('jit', 'off', false)") == "off"

            # Transaction rollback + commit
            try:
                async with conn.transaction():
                    await conn.execute("INSERT INTO t_drv VALUES (88, 'rolled', 1.00)")
                    raise RuntimeError("force rollback")
            except RuntimeError:
                pass
            assert await conn.fetchval("SELECT COUNT(*) FROM t_drv WHERE id = 88") == 0

            # Pool acquire/release (exercises UNLISTEN *, CLOSE ALL, RESET ALL, pg_advisory_unlock_all)
        finally:
            await conn.close()

        pool = await asyncpg.create_pool(
            host="127.0.0.1", port=port, user="postgres", password=token, database="iceblood", ssl=ctx, min_size=1, max_size=2,
        )
        try:
            async with pool.acquire() as pc:
                assert await pc.fetchval("SELECT COUNT(*) FROM t_drv") == 3
            async with pool.acquire() as pc:
                assert await pc.fetchval("SELECT SUM(id) FROM t_drv") == 6
        finally:
            await pool.close()

    asyncio.run(go())
    print("[OK] Driver 3/6: asyncpg (binary Extended + prepared + 1D/2D arrays + type introspection + tx + pool)")


def _check_sqlalchemy_sync(driver: str, port: int, token: str):
    import sqlalchemy as sa
    from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

    class Base(DeclarativeBase):
        pass

    class SaItem(Base):
        __tablename__ = "t_sa_orm"
        id: Mapped[int] = mapped_column(sa.Integer, primary_key=True)
        name: Mapped[str] = mapped_column(sa.String)

    engine = sa.create_engine(
        f"postgresql+{driver}://postgres:{token}@127.0.0.1:{port}/iceblood",
        connect_args={"sslmode": "require"},
    )
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as sc:
            sc.execute(sa.text("CREATE OR REPLACE TABLE t_sa_orm (id INT PRIMARY KEY, name VARCHAR)"))
        with engine.connect() as sc:
            res = sc.execute(sa.text("SELECT id, name, amt FROM t_drv WHERE id = :id"), {"id": 2}).fetchall()
            assert res == [(2, "beta", decimal.Decimal("-3.25"))], f"{driver}: {res}"
        with warnings.catch_warnings():
            warnings.simplefilter("error", sa.exc.SAWarning)
            insp = sa.inspect(engine)
            assert insp.default_schema_name == "main", f"{driver} default_schema_name={insp.default_schema_name!r}"
            assert "main" in insp.get_schema_names()
            assert "t_drv" in insp.get_table_names()
            assert "v_drv" in insp.get_view_names()
            cols = insp.get_columns("t_drv")
            assert [c["name"] for c in cols] == ["id", "name", "amt"], f"{driver} inspect columns={cols}"
            assert isinstance(cols[0]["type"], sa.Integer), f"{driver} id type={cols[0]['type']!r}"
            assert isinstance(cols[1]["type"], sa.String), f"{driver} name type={cols[1]['type']!r}"
            assert isinstance(cols[2]["type"], sa.Numeric) and cols[2]["type"].precision == 10 and cols[2]["type"].scale == 2, f"{driver} amt type={cols[2]['type']!r}"
            assert insp.get_pk_constraint("t_drv")["constrained_columns"] == []
            assert insp.get_foreign_keys("t_drv") == []
            assert insp.get_unique_constraints("t_drv") == []
            assert insp.get_check_constraints("t_drv") == []
            assert insp.get_indexes("t_drv") == []
            vdef = insp.get_view_definition("v_drv")
            assert vdef and "t_drv" in vdef, f"{driver} view def={vdef!r}"

        # INSERT ... RETURNING + rollback in explicit transaction
        with engine.connect() as sc:
            ret = sc.execute(
                sa.text("INSERT INTO t_drv VALUES (:id, :name, :amt) RETURNING id, name"),
                {"id": 91, "name": f"ret_{driver}", "amt": decimal.Decimal("1.50")},
            ).fetchall()
            assert ret == [(91, f"ret_{driver}")], f"{driver} returning={ret}"
            sc.rollback()
        with engine.connect() as sc:
            assert sc.execute(sa.text("SELECT COUNT(*) FROM t_drv WHERE id = 91")).scalar() == 0

        # ORM round trip
        with Session(engine) as sess:
            sess.add(SaItem(id=1, name=f"orm_{driver}"))
            sess.commit()
        with Session(engine) as sess:
            got = sess.execute(sa.select(SaItem).where(SaItem.id == 1)).scalar_one()
            assert got.name == f"orm_{driver}", f"{driver} orm={got.name!r}"

        # Server-side cursors (stream_results=True)
        with engine.connect().execution_options(stream_results=True, max_row_buffer=1) as sc:
            streamed = sc.execute(
                sa.text("SELECT id, name FROM t_drv WHERE id >= :lo ORDER BY id"),
                {"lo": 1},
            ).fetchall()
            assert streamed == [(1, "alpha"), (2, "beta"), (3, "gamma")], f"{driver} cursor={streamed}"
    finally:
        engine.dispose()


def _check_sqlalchemy_asyncpg(port: int, token: str):
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

    class Base(DeclarativeBase):
        pass

    class SaItem(Base):
        __tablename__ = "t_sa_orm"
        id: Mapped[int] = mapped_column(sa.Integer, primary_key=True)
        name: Mapped[str] = mapped_column(sa.String)

    async def go():
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        engine = create_async_engine(
            f"postgresql+asyncpg://postgres:{token}@127.0.0.1:{port}/iceblood",
            connect_args={"ssl": ctx},
        )
        try:
            async with engine.connect() as ac:
                ac_auto = await ac.execution_options(isolation_level="AUTOCOMMIT")
                await ac_auto.execute(sa.text("CREATE OR REPLACE TABLE t_sa_orm (id INT PRIMARY KEY, name VARCHAR)"))
            async with engine.connect() as ac:
                res = (await ac.execute(sa.text("SELECT id, name, amt FROM t_drv WHERE id = :id"), {"id": 2})).fetchall()
                assert res == [(2, "beta", decimal.Decimal("-3.25"))], f"asyncpg: {res}"

            def do_inspect(sync_conn):
                with warnings.catch_warnings():
                    warnings.simplefilter("error", sa.exc.SAWarning)
                    insp = sa.inspect(sync_conn)
                    assert insp.default_schema_name == "main", f"asyncpg default_schema_name={insp.default_schema_name!r}"
                    assert "main" in insp.get_schema_names()
                    assert "t_drv" in insp.get_table_names()
                    assert "v_drv" in insp.get_view_names()
                    cols = insp.get_columns("t_drv")
                    assert [c["name"] for c in cols] == ["id", "name", "amt"], f"asyncpg inspect columns={cols}"
                    assert isinstance(cols[0]["type"], sa.Integer), f"asyncpg id type={cols[0]['type']!r}"
                    assert isinstance(cols[1]["type"], sa.String), f"asyncpg name type={cols[1]['type']!r}"
                    assert isinstance(cols[2]["type"], sa.Numeric) and cols[2]["type"].precision == 10 and cols[2]["type"].scale == 2, f"asyncpg amt type={cols[2]['type']!r}"
                    assert insp.get_pk_constraint("t_drv")["constrained_columns"] == []
                    assert insp.get_foreign_keys("t_drv") == []
                    assert insp.get_unique_constraints("t_drv") == []
                    assert insp.get_check_constraints("t_drv") == []
                    assert insp.get_indexes("t_drv") == []
                    vdef = insp.get_view_definition("v_drv")
                    assert vdef and "t_drv" in vdef, f"asyncpg view def={vdef!r}"

            async with engine.connect() as ac:
                await ac.run_sync(do_inspect)

            # INSERT ... RETURNING + rollback
            async with engine.connect() as ac:
                ret = (await ac.execute(
                    sa.text("INSERT INTO t_drv VALUES (:id, :name, :amt) RETURNING id, name"),
                    {"id": 92, "name": "ret_asyncpg", "amt": decimal.Decimal("1.50")},
                )).fetchall()
                assert ret == [(92, "ret_asyncpg")], f"asyncpg returning={ret}"
                await ac.rollback()
            async with engine.connect() as ac:
                assert (await ac.execute(sa.text("SELECT COUNT(*) FROM t_drv WHERE id = 92"))).scalar() == 0

            # ORM round trip
            async with AsyncSession(engine) as sess:
                sess.add(SaItem(id=1, name="orm_asyncpg"))
                await sess.commit()
            async with AsyncSession(engine) as sess:
                got = (await sess.execute(sa.select(SaItem).where(SaItem.id == 1))).scalar_one()
                assert got.name == "orm_asyncpg", f"asyncpg orm={got.name!r}"

            # Server-side cursors (stream_results=True)
            async with engine.connect() as ac:
                sc = await ac.execution_options(stream_results=True, max_row_buffer=1)
                res = await sc.stream(
                    sa.text("SELECT id, name FROM t_drv WHERE id >= :lo ORDER BY id"),
                    {"lo": 1},
                )
                streamed = await res.fetchall()
                assert streamed == [(1, "alpha"), (2, "beta"), (3, "gamma")], f"asyncpg cursor={streamed}"
        finally:
            await engine.dispose()

    asyncio.run(go())


def run_psycopg2_sqlalchemy(port: int, token: str):
    import psycopg2

    # psycopg2 direct
    conn = psycopg2.connect(
        host="127.0.0.1", port=port, user="postgres", password=token, dbname="iceblood", sslmode="require",
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM t_drv ORDER BY id")
            assert cur.fetchall() == [(1, "alpha"), (2, "beta"), (3, "gamma")]
        conn.commit()
    finally:
        conn.close()

    # SQLAlchemy 2.x across psycopg2, psycopg (v3), and asyncpg
    _check_sqlalchemy_sync("psycopg2", port, token)
    _check_sqlalchemy_sync("psycopg", port, token)
    _check_sqlalchemy_asyncpg(port, token)
    print("[OK] Driver 4/6: SQLAlchemy 2.x on psycopg2, psycopg3, and asyncpg (connect + inspect + ORM + params + RETURNING + tx rollback + cursors)")


def run_node_pg(port: int, token: str):
    node_dir = os.environ.get("NODE_PG_DIR", "/tmp/pgwire-node-driver")
    node_modules = os.path.join(node_dir, "node_modules")
    if not shutil.which("node") or not os.path.isdir(node_modules):
        _require_or_skip("node-postgres")
        return
    script = f"""
const {{ Client }} = require('{node_modules}/pg');
(async () => {{
  const c = new Client({{
    host: '127.0.0.1', port: {port}, user: 'postgres', password: {token!r}, database: 'iceblood',
    ssl: {{ rejectUnauthorized: false }},
  }});
  await c.connect();
  // Simple query
  const r1 = await c.query('SELECT COUNT(*)::int AS n FROM t_drv');
  if (r1.rows[0].n !== 3) throw new Error('expected 3, got ' + JSON.stringify(r1.rows));
  // Named prepared statement reused twice
  const q = {{ name: 'get_drv', text: 'SELECT id, name FROM t_drv WHERE id = $1', values: [2] }};
  const r2 = await c.query(q);
  if (r2.rows[0].name !== 'beta') throw new Error('expected beta, got ' + JSON.stringify(r2.rows));
  const r3 = await c.query({{ ...q, values: [3] }});
  if (r3.rows[0].name !== 'gamma') throw new Error('expected gamma, got ' + JSON.stringify(r3.rows));
  // Transaction rollback
  await c.query('BEGIN');
  await c.query('INSERT INTO t_drv VALUES ($1, $2, $3)', [77, 'node_ghost', '1.23']);
  await c.query('ROLLBACK');
  const r4 = await c.query('SELECT COUNT(*)::int AS n FROM t_drv WHERE id = 77');
  if (r4.rows[0].n !== 0) throw new Error('node rollback failed');
  await c.end();
}})().catch(e => {{ console.error(e); process.exit(1); }});
"""
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, f"node-postgres failed:\n{r.stdout}\n{r.stderr}"
    print("[OK] Driver 5/6: node-postgres (pg v8) SSL + Simple + named prepared reuse + tx rollback")


def run_pgx_go(port: int, token: str):
    go_dir = os.environ.get("GO_PGX_DIR", "/tmp/pgwire-go-driver")
    if not shutil.which("go") or not os.path.isfile(os.path.join(go_dir, "go.mod")):
        _require_or_skip("pgx/v5 Go module")
        return
    go_src = f"""package main

import (
	"context"
	"fmt"
	"os"

	"github.com/jackc/pgx/v5"
)

func main() {{
	ctx := context.Background()
	dsn := "postgres://postgres:{token}@127.0.0.1:{port}/iceblood?sslmode=require"

	// 1. Default CacheStatement mode (Describe + binary params/results)
	conn, err := pgx.Connect(ctx, dsn)
	if err != nil {{ panic(err) }}
	defer conn.Close(ctx)

	var id int32
	var name string
	if err := conn.QueryRow(ctx, "SELECT id, name FROM t_drv WHERE id = $1", 1).Scan(&id, &name); err != nil {{
		panic(fmt.Errorf("CacheStatement scan: %w", err))
	}}
	if id != 1 || name != "alpha" {{
		panic(fmt.Sprintf("unexpected row: %d %q", id, name))
	}}

	// 2. Pipelined Batch
	b := &pgx.Batch{{}}
	b.Queue("SELECT name FROM t_drv WHERE id = $1", 2)
	b.Queue("SELECT name FROM t_drv WHERE id = $1", 3)
	br := conn.SendBatch(ctx, b)
	var n2, n3 string
	if err := br.QueryRow().Scan(&n2); err != nil {{ panic(err) }}
	if err := br.QueryRow().Scan(&n3); err != nil {{ panic(err) }}
	if err := br.Close(); err != nil {{ panic(err) }}
	if n2 != "beta" || n3 != "gamma" {{
		panic(fmt.Sprintf("batch mismatch: %q %q", n2, n3))
	}}

	// 3. Explicit transaction rollback
	tx, err := conn.Begin(ctx)
	if err != nil {{ panic(err) }}
	if _, err := tx.Exec(ctx, "INSERT INTO t_drv VALUES ($1, $2, 1.00)", 66, "pgx_ghost"); err != nil {{
		panic(err)
	}}
	if err := tx.Rollback(ctx); err != nil {{ panic(err) }}
	var cnt int64
	if err := conn.QueryRow(ctx, "SELECT COUNT(*) FROM t_drv WHERE id = 66").Scan(&cnt); err != nil {{ panic(err) }}
	if cnt != 0 {{ panic(fmt.Sprintf("pgx rollback failed: cnt=%d", cnt)) }}

	// 4. QueryExecModeSimpleProtocol
	var simple int32
	if err := conn.QueryRow(ctx, "SELECT 123", pgx.QueryExecModeSimpleProtocol).Scan(&simple); err != nil {{
		panic(err)
	}}
	if simple != 123 {{ os.Exit(2) }}

	// 5. CopyFrom (native binary COPY FROM STDIN in pgx/v5!)
	if _, err := conn.Exec(ctx, "CREATE OR REPLACE TABLE t_pgx_copy (id INT, name VARCHAR)"); err != nil {{
		panic(err)
	}}
	copyCount, err := conn.CopyFrom(
		ctx,
		pgx.Identifier{{"t_pgx_copy"}},
		[]string{{"id", "name"}},
		pgx.CopyFromRows([][]any{{
			{{int32(100), "pgx_one"}},
			{{int32(200), "pgx_two"}},
			{{int32(300), nil}},
		}}),
	)
	if err != nil {{ panic(fmt.Errorf("CopyFrom: %w", err)) }}
	if copyCount != 3 {{ panic(fmt.Sprintf("CopyFrom count=%d", copyCount)) }}
	var csum int64
	if err := conn.QueryRow(ctx, "SELECT SUM(id) FROM t_pgx_copy").Scan(&csum); err != nil {{ panic(err) }}
	if csum != 600 {{ panic(fmt.Sprintf("CopyFrom sum=%d", csum)) }}
}}
"""
    main_go = os.path.join(go_dir, "main.go")
    with open(main_go, "w") as f:
        f.write(go_src)
    r = subprocess.run(["go", "run", "."], cwd=go_dir, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, f"pgx/v5 failed:\n{r.stdout}\n{r.stderr}"
    print("[OK] Driver 6/6: pgx/v5 (Go) CacheStatement + binary + SendBatch + CopyFrom (binary) + tx + SimpleProtocol")


def run(binary: str):
    token = "multi-driver-secret!"
    with PgServer(binary, token=token, tls=True, allow_writes=True, queries=4) as srv:
        run_psql(srv.pg_port, token)
        run_psycopg3(srv.pg_port, token)
        run_asyncpg(srv.pg_port, token)
        run_psycopg2_sqlalchemy(srv.pg_port, token)
        run_node_pg(srv.pg_port, token)
        run_pgx_go(srv.pg_port, token)
    print("drivers.py: ALL 6 DRIVERS PASSED")


if __name__ == "__main__":
    run(sys.argv[1])
