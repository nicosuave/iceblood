"""many_files.py ICEBLOOD SEED ROUNDS: COPY with PER_THREAD_OUTPUT and INSERT, CREATE TABLE AS into plain and partitioned tables whose files are
small, so that several grow side by side, against DuckDB. A round may change its mind halfway (numbers that outgrow their type), fail in some row, or be
stopped by a signal: then the table has the rows it had, and no file is left that it doesn't name. Two inserts at once add both their rows."""
import os, random, signal, subprocess, sys, tempfile, time
import duckdb

ICE, SEED, ROUNDS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R, db = random.Random(SEED), duckdb.connect(config={'memory_limit': '3GB'})
ROWS, bad, seen = R.choice([900_000, 2_000_000]), 0, {}
D = tempfile.TemporaryDirectory(prefix='many-files-')
H, SRC = D.name, f"'{D.name}/src.parquet'"
db.execute(f"""copy (select i id, (hash(i) % 97)::int k, md5(i::varchar) s, case when i % 7 > 0 then i % 1000 / 4.0 end x, case when i % 13 > 0 then 'v' || hash(i, 1) % 500 end v,
  case when i = {ROWS * 9 // 10} then 9000000000000000000 else 4 end::bigint big, date '2026-01-01' + (i * 90 // {ROWS})::int d from range({ROWS}) r(i)) to {SRC} (row_group_size {R.choice([20000, 122880])})""")


def run(sql, *more, stop=None):
    p = subprocess.Popen([ICE, '--no-init', '--folder', H, '--temp', H + '/temp', *more, sql], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if stop is not None: time.sleep(stop); p.send_signal(R.choice([signal.SIGINT, signal.SIGTERM]))
    out, err = p.communicate(timeout=120)
    return p.returncode, out, err


def wrong(what, *more):
    global bad
    bad += 1; print('WRONG', what, *[str(x)[:500] for x in more], flush=True)


def digest(rel): return db.execute(f"select count(*), sum(hash(id, k, s, x, v)::hugeint), sum(big::hugeint)::varchar, min(d), max(d) from {rel}").fetchone()


def files(at): return {os.path.join(a, f) for a, _, fs in os.walk(at) for f in fs}


def query():
    """Rows with the columns of the source, whether they fail, and the same for DuckDB."""
    where = R.choice(['', '', '', ' where k < 40', ' where x is not null', f' where id > {ROWS // 2}', ' where id < 0', ' where id < 100'])
    big = R.choice(['big', 'big', 'big', 'big::hugeint * 2'])
    q = R.choice([f'select id, k, s, x, v, {big} big, d from S{where}'] * 3 + [f'select id, k, s, x, v, {big} big, d from S{where} union all select -id, k, s, x, null, 1, d from S where k = 3',
        f'select a.id, k, s, x, w v, {big} big, d from S a left join (select id * 3 id, v w from S where id < 90000) b on a.id = b.id{where.replace("id", "a.id")}',
        f'select id, k, s, x, v, {big} big, d from S{where} order by s', f'select max(id) id, any_value(k) k, s, max(x) x, max(v) v, sum(big) big, max(d) d from S{where} group by s'])
    return q.replace('S a', SRC + ' a').replace('from S', f'from {SRC}'), 'hugeint' in q


def limits(): return R.choice([[], [], ['--memory', '80'], ['--memory', '300']]) + R.choice([[], [], ['--workers', '2'], ['--workers', '16']])


def copying(n):
    q, outgrows = query()
    fails, stop = R.random() < .15, R.uniform(.02, .5) if R.random() < .3 else None
    if fails: q = f"select id, case when id = {ROWS * 8 // 10} then error('late') else k end k, s, x, v, big, d from {SRC}"
    opts = ['format parquet', 'per_thread_output'] + R.choice([[], [f"file_size_bytes '{R.choice([1, 4, 30])}MB'"], [f'row_groups_per_file {R.choice([1, 3])}'], [f'row_group_size {R.choice([3000, 50000])}']])
    out = f'{H}/out{n}'
    there = R.random() < .3
    if there:
        os.mkdir(out); db.execute(f"copy (select 1 one) to '{out}/old.parquet'"); opts.append(R.choice(['overwrite_or_ignore', 'overwrite', 'append']))
    more = limits()
    code, _, err = run(f"copy ({q}) to '{out}' ({', '.join(opts)})", *more, stop=stop)
    new = {f for f in files(out) if not f.endswith('old.parquet')}
    # The time is printed once the copy is done: that signal came too late.
    if 'time_us=' in err: code = 0
    kind = 'stopped' if stop and code else 'failed' if fails else 'copied'
    seen[kind] = seen.get(kind, 0) + 1
    if kind == 'copied':
        if code: wrong(kind, opts, more, q, err)
        elif digest(f"read_parquet({sorted(new)})") != digest(f'({q})'): wrong(kind, opts, more, q, digest(f"read_parquet({sorted(new)})"), digest(f'({q})'))
    elif not code or new: wrong(f'{kind} but', code, opts, more, q, new, err)
    if there and 'overwrite' not in opts and not os.path.exists(f'{out}/old.parquet'): wrong('the old file is gone', opts, kind)
    subprocess.run(['rm', '-r', '-f', out])


def inserting(n):
    t, at = f't{n}', f'{H}/t{n}'
    how = R.choice(['', '', ' partitioned by (bucket(5, id))', ' partitioned by (month(d))', ' partitioned by (k)'])
    size = f" with ('write.target-file-size-bytes' = '{R.choice([300_000, 2_000_000, 20_000_000])}')"
    code, _, err = run(f"create table {t} (id bigint, k int, s varchar, x double, v varchar, big bigint, d date){how}{size}" + (f'; alter table {t} write ordered by k, id' if R.random() < .3 else ''))
    if code: return wrong('create', err, how, size)
    db.execute(f'create or replace table have as select id, k, s, x::double x, v, big, d from {SRC} limit 0')
    for step in range(3):
        q, _ = query(); q = q.replace('big::hugeint * 2', 'big'); more = limits()
        kind = R.choice(['insert', 'insert', 'failed', 'stopped', 'stopped', 'pair', 'self'])
        if kind == 'self': q = f'select id + 1 id, k, s, x, v, big, d from {t} where k < 50'
        if kind == 'failed': q = f"select id, k, s, x, v, case when id = {ROWS * 8 // 10} then error('late') else big end big, d from {SRC}"
        mine = q.replace(f'from {t} ', 'from have ')
        if kind == 'pair':
            ps = [subprocess.Popen([ICE, '--no-init', '--folder', H, f'insert into {t} {q}'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
            errs = [p.communicate(timeout=120)[1] for p in ps]; code = max(p.returncode for p in ps); err = errs
        else: code, _, err = run(f'insert into {t} {q}', *more, stop=R.uniform(.02, .6) if kind == 'stopped' else None)
        if kind == 'stopped' and not code: kind = 'insert'
        if kind in ('insert', 'pair', 'self') and code: wrong(kind, how, size, more, q, err); break
        if kind == 'failed' and not code: wrong('did not fail', q)
        if kind in ('insert', 'pair', 'self'):
            for _ in range(2 if kind == 'pair' else 1): db.execute(f'insert into have select * from ({mine})')
        elif kind == 'stopped' and int(run(f'select count(*) from {t}')[1].split()[1]) != db.execute('select count(*) from have').fetchone()[0]:
            # The commit was made before the signal came.
            db.execute(f'insert into have select * from ({mine})'); kind = 'stopped late'
        seen[kind] = seen.get(kind, 0) + 1
        on = files(at + '/data')
        code, out, err = run(f"copy (select file_path from {t}.files) to '{H}/files.csv' (format csv, header false)")
        named = {f.strip().removeprefix('file://') for f in open(f'{H}/files.csv')}
        if on != named: wrong(f'files after {kind}', how, size, more, q, len(on), len(named), sorted(on ^ named)[:2])
        got, want = (digest(f"read_parquet({sorted(named)}, hive_partitioning=false)") if named else None), digest('have')
        if (got or want) != want or not named and want[0]: wrong(kind, how, size, more, q, got, want); break
    subprocess.run(['rm', '-r', '-f', at])


for n in range(ROUNDS): R.choice([copying, inserting])(n)
left = files(H + '/temp') if os.path.exists(H + '/temp') else ()
if left: wrong('spilled files are left', left)
print(f'seed {SEED}: {ROUNDS} rounds, {seen}, {bad} wrong'); sys.exit(bad > 0)
