"""Changes to a table of 3 million rows, timed, with the same statements in DuckDB to compare the results.

    large_table.py ICEBLOOD
"""
import subprocess, sys, tempfile, time
import duckdb

ice, dir = sys.argv[1], tempfile.mkdtemp(prefix="iceblood-large-")
db = duckdb.connect()


def run(sql):
    t = time.time()
    p = subprocess.run([ice, "--warehouse", dir, sql], capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"{sql[:200]}\n{p.stderr}")
    return [x for x in p.stdout.splitlines() if "time_us" not in x][1:], time.time() - t


def digits(name, n):
    return f"(select unnest([{','.join(map(str, range(n)))}]) {name})"


for version in (2, 3):
    db.execute("create or replace table big (id bigint, g int, s varchar, d double, n decimal(12,2))")
    run(f"create table big (id bigint, g int, s varchar, d double, n decimal(12,2)) with ('format-version' = '{version}')")
    fill = f"""insert into big select a*1000+b, (a*7+b)%100, 'name ' || ((a*31+b*17)%5000), a+b*0.5, a*1.01
        from (select x*100+y a from {digits('x', 30)} p, {digits('y', 100)} q) l, (select x*100+y b from {digits('x', 10)} p, {digits('y', 100)} q) r"""
    for sql in [
        fill,
        "delete from big where g = 7",
        "update big set d = d + 1 where g = 8",
        "merge into big using (select id * 3 as id, 'm' as s from big where id < 100000) u using (id) when matched then update set s = u.s when not matched then insert (id) values (id)",
        "delete from big where id >= 2000000",
    ]:
        got, took = run(sql)
        want = db.execute(sql).fetchone()[0]
        print(f"version {version}: {took:6.2f} s  {got[0]:>8} rows  {sql.split(chr(10))[0][:70]}")
        check = "select count(*), sum(d), count(distinct s), sum(g), sum(n) from big"
        a, b = run(check)[0][0].split(","), db.execute(check).fetchone()
        if int(got[0]) != want or any(float(x) != float(y) for x, y in zip(a, b)):
            sys.exit(f"DuckDB differs: {want} rows, {b} against {a}")
    run("truncate big")
    subprocess.run(["rm", "-rf", f"{dir}/big"], check=True)
