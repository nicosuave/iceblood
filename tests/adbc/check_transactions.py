"""Transactions through the driver, against `iceblood serve --allow-writes`.

    python check_transactions.py URL READ_ONLY_URL
"""
import warnings

from common import *


def manual():
    return dbapi.connect(driver=LIB, db_kwargs={"uri": URL}, autocommit=False)


def run(conn, sql, parameters=None):
    with conn.cursor() as cur:
        cur.execute(sql, parameters)


def rows(conn, sql):
    return [tuple(r.values()) for r in query(conn, sql).to_pylist()]


other = connect()
run(other, "create table t (k bigint, v varchar)")
conn = manual()


def committed():
    run(conn, "insert into t values (?, ?)", (1, "a"))
    run(conn, "insert into t values (2, 'b')")
    assert rows(conn, "select count(*) from t") == [(2,)]
    assert rows(other, "select count(*) from t") == [(0,)]
    conn.commit()
    assert rows(other, "select k, v from t order by k") == [(1, "a"), (2, "b")]
    conn.commit()


def rolled_back():
    run(conn, "delete from t")
    assert rows(conn, "select count(*) from t") == [(0,)]
    conn.rollback()
    assert rows(conn, "select count(*) from t") == rows(other, "select count(*) from t") == [(2,)]
    conn.rollback()


def after_a_failure():
    run(conn, "insert into t values (3, 'c')")
    try:
        run(conn, "select nope from t")
        assert False
    except dbapi.Error:
        pass
    try:
        conn.commit()
        assert False, "committed"
    except dbapi.Error:
        pass
    # The next statement begins another one.
    run(conn, "insert into t values (4, 'd')")
    conn.commit()
    assert rows(other, "select k from t order by k") == [(1,), (2,), (4,)]


def conflict():
    second = manual()
    run(conn, "update t set v = 'x' where k = 1")
    run(second, "update t set v = 'y' where k = 1")
    conn.commit()
    try:
        second.commit()
        assert False, "both committed"
    except dbapi.Error as e:
        assert "40001" in str(getattr(e, "sqlstate", "")), e
    run(second, "update t set v = 'y' where k = 1")
    second.commit()
    second.close()
    assert rows(other, "select v from t where k = 1") == [("y",)]


def closed():
    second = manual()
    run(second, "delete from t")
    second.close()
    assert rows(other, "select count(*) from t") == [(3,)]
    # Its place is free at once, so more of them than there is room for can follow each other.
    for _ in range(8):
        second = manual()
        assert rows(second, "select count(*) from t") == [(3,)]
        second.close()


def new_table():
    run(conn, "create table made (a bigint, b varchar)")
    assert conn.adbc_get_table_schema("made").names == ["a", "b"]
    refuse("others don't see it", lambda: other.adbc_get_table_schema("made"), "42P01")
    conn.rollback()


def switched():
    second = manual()
    option = second.adbc_connection.get_option
    assert option("adbc.connection.autocommit") == "false" and option("adbc.connection.readonly") == "false"
    run(second, "insert into t values (9, 'i')")
    second.adbc_connection.set_autocommit(True)
    assert option("adbc.connection.autocommit") == "true"
    assert rows(other, "select count(*) from t where k = 9") == [(1,)]
    run(second, "delete from t where k = 9")
    assert rows(other, "select count(*) from t where k = 9") == [(0,)]
    refuse("commit with autocommit", second.adbc_connection.commit, "autocommit is on")
    second.close()


def side_by_side():
    """The first statements of a connection from many threads are all in one transaction."""
    def one(k, i):
        for _ in range(100):
            try:
                return run(conn, f"insert into t values ({100 + k}, 'p')")
            except dbapi.Error as e:
                if "55006" not in str(getattr(e, "sqlstate", "")):
                    raise
                time.sleep(0.01)
        raise TimeoutError
    in_threads(one, threads=4, rounds=2)
    assert rows(other, "select count(*) from t where k >= 100") == [(0,)]
    conn.commit()
    assert rows(other, "select count(*) from t where k >= 100") == [(8,)]


def read_only():
    with warnings.catch_warnings(record=True) as told:
        warnings.simplefilter("always")
        plain = dbapi.connect(driver=LIB, db_kwargs={"uri": sys.argv[2]})
    assert any("autocommit" in str(w.message) for w in told), told
    assert query(plain, "select 1 as x").num_rows == 1
    assert plain.adbc_connection.get_option("adbc.connection.readonly") == "true"
    refuse("autocommit off on a server that only reads", lambda: plain.adbc_connection.set_autocommit(False), "--allow-writes")
    plain.close()


check("commit", committed)
check("rollback", rolled_back)
check("a statement that fails", after_a_failure)
check("two that change the same row", conflict)
check("closing rolls back", closed)
check("a table of the transaction", new_table)
check("autocommit off and on", switched)
check("statements side by side", side_by_side)
check("a server that only reads", read_only)
conn.close()
other.close()
finish()
