"""COPY of joins whose build side is split on disk, against DuckDB: their rows go to the file piece by piece.

usage: poured_joins.py ICEBLOOD SEED ROUNDS [WORKERS]

Each round joins random tables of texts, whole numbers (some past 64 bits), decimals and NULLs, by one to three keys that are columns or
computed, alone or as branches of a UNION ALL that share a grouping, and copies it to Parquet, CSV or a partitioned folder, sometimes
ordered. The memory limit is low enough that most of them spill. What was written is compared as a bag of rows."""
import os,random,re,shutil,subprocess,sys,tempfile
import duckdb
BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); WORKERS = sys.argv[4] if len(sys.argv) > 4 else '4'
R = random.Random(SEED); D = tempfile.mkdtemp(prefix='poured-'); c = duckdb.connect(); c.execute("set threads=4")
def u(e): return f"md5(({e})::varchar)"
ROWS = 300_000
for t in ('x', 'y', 'z'):
    c.execute(f"""copy (select i id, case when h%7=0 then null else {u('h%150000')} end s, 'chan'||(h%3) a, (h%200000)::bigint k, case when h%5=0 then null else (h%90000)::integer end j,
      case when h%50000=1 then 170141183460469231731687303715::hugeint+h%9 else h%120000 end g, ((h%70000)/100.0)::decimal(12,2) d, {u('i')} w, 'name '||(h%1000) n, i*0.5 f
      from (select i, (hash(i*31+{ord(t)*SEED})>>8)::bigint h from range({ROWS}) q(i))) to '{D}/{t}.parquet' (format parquet, row_group_size 40000)""")
KEYS = [('s','s'),('a','a'),('k','k'),('j','j'),('g','g'),('d','d'),('k','j'),('j','k'),('k+1','k'),("lower(s)",'s'),('k','g'),('g','k')]
def keys(l, r):
    ks = R.sample(KEYS, R.choice([1,1,2,3]))
    if R.random() < .2: ks.append(R.choice([k for k in KEYS if k[0] == ks[0][0] or k[1] == ks[0][1]]))
    if all(k[0] == 'a' for k in ks): ks.append(('s','s'))
    q = lambda e, t: e.replace('lower(s)', f'lower({t}.s)') if 'lower' in e else f'{t}.{e}'
    return ' and '.join(f'{q(a,l)}={q(b,r)}' for a, b in ks), ks
def one(o):
    kind = R.choice(['left']*4+['inner','inner','full','right','semi','anti']); on, ks = keys('l', 'r')
    side = R.choice(['x','y']); right = R.choice(["'%s/z.parquet'"%D, 'g'])
    cols = 'l.*' if kind in ('semi','anti') else R.choice(['l.id, l.s, r.w, r.f', 'l.*, r.w rw, r.d rd, r.g rg', 'l.w, coalesce(r.n, l.n) c, r.s, l.k+1 k1, r.j'])
    where = R.choice(['']*4+[' where l.id%3>0'] + ([' where r.f is null or r.f>9'] if kind not in ('semi','anti') else []))
    return kind, side, right, cols, on, where
def q():
    form = R.choice(['one','one','union','union','grouped','chain']); kind, side, right, cols, on, where = one(0)
    g = f"g as (select s,a,k,j,g,d,max(w) w,min(n) n,sum(id)*0.5 f from '{D}/z.parquet' group by all)"
    b = lambda side, extra: f"select {extra} {cols} from '{D}/{side}.parquet' l {kind} join {right} r on {on}{where}"
    if form == 'union':
        k2 = kind if kind not in ('semi','anti') else 'left'
        cols2 = cols if kind not in ('semi','anti') else 'l.id, r.w, r.f'
        return f"with {g} " + ' union all '.join(f"select '{t}' o, {cols2} from '{D}/{t}.parquet' l {k2} join {right} r on {o}{where}" for t, o in (('x', on), ('y', ' and '.join(reversed(on.split(' and '))) if R.random() < .5 else on)))
    if form == 'grouped': return f"with {g} select a, count(*) n, max(w) m from (select l.a, l.w from '{D}/{side}.parquet' l {kind} join {right} r on {on}{where}) group by all"
    if form == 'chain': return f"with {g} select l.id, l.w, r.w rw, z2.n zn from '{D}/{side}.parquet' l left join {right} r on {on} left join '{D}/y.parquet' z2 on l.k=z2.k and l.a=z2.a"
    return f"with {g} {b(side, '')}"
# One column compared with two others, and the same keys in another order: a table that was split for one join may not suit the next.
X, Y, Z = (f"'{D}/{t}.parquet'" for t in 'xyz')
FIXED = [f"select l.w lw, l.id, r.w rw from {Y} l left join {Z} r on l.k=r.k and l.k=r.id", f"select l.w lw, l.id, r.w rw from {Y} l left join {Z} r on l.k=r.k and l.k=r.k+0",
  f"select r.w rw, l.id from {Y} l right join {Z} r on l.s=r.s and lower(l.s)=r.s",
  f"with g as (select s, k, max(w) w from {Z} group by all) select l.w lw, l.id, r.w rw from {X} l left join g r on l.s=r.s and l.k=r.k union all select l.w, l.id, r.w from {Y} l left join g r on l.k=r.k and l.s=r.s",
  # Rows with a null key go to the output while the others are split.
  f"select l.w lw, l.id, r.w rw, r.id rid from (select id, w, case when id % 5 = 0 then k end k, s from {Y}) l left join {Z} r on l.k=r.k and l.s=r.s",
  f"select l.w lw, l.id, r.w rw from (select id, w, null::bigint k from {Y}) l left join {Z} r on l.k=r.k",
  f"select l.w lw, l.id from (select id, w, case when id % 3 = 0 then s end s from {Y}) l anti join {Z} r on l.s=r.s"]
bad = spilled = errs = 0
for i in range(N):
    s = FIXED[i] if i < len(FIXED) else q(); limit = R.choice(['30','45','60','100']); fmt = R.choice(['parquet']*4+['csv','part']); order = R.random() < .15 and fmt == 'parquet'
    out = f'{D}/out'; shutil.rmtree(out, True); os.path.exists(out) and os.remove(out)
    names = [x[0] for x in c.execute(f"describe {s}").fetchall()]
    if fmt == 'part' and names[0] != 'o': fmt = 'parquet'
    body = f"select * from ({s}) order by 1, 2" if order else s
    opt = {'parquet':'format parquet','csv':'format csv, header','part':'format parquet, partition_by (o)'}[fmt]
    p = subprocess.run([BIN,'--no-init','--temp',D+'/tmp','--workers',WORKERS,'--memory',limit,'--profile-output',D+'/p.json',f"copy ({body}) to '{out}' ({opt})"],capture_output=True,text=True)
    if p.returncode:
        errs += 1; print('ERR', limit, fmt, p.stderr.strip()[-300:], '\n ', body, flush=True); continue
    w = re.search(r'"iceblood.spill_written_bytes": ?(\d+)', open(D+'/p.json').read()); spilled += w is not None and int(w[1]) > 0
    read = {'parquet':f"read_parquet('{out}')",'csv':f"read_csv('{out}', header=true, all_varchar=true)",'part':f"read_parquet('{out}/**/*.parquet', hive_partitioning=true)"}[fmt]
    cast = lambda n: f'coalesce(cast("{n}" as varchar),\'\')'
    norm = lambda f: f"select {', '.join(cast(n) for n in names)} from {f}"
    h = lambda f: c.execute(f"select count(*), sum(hash(t)::hugeint) from ({norm(f)}) t").fetchall()
    # Without rows there are no partitions, and no files.
    if fmt == 'part' and not any(files for _, _, files in os.walk(out)):
        if c.execute(f'select count(*) from ({s})').fetchone()[0]: bad += 1; print('BAD, no files', limit, body, flush=True)
        continue
    if h(read) != h(f'({s})'): bad += 1; print('BAD', limit, fmt, h(read), h(f'({s})'), '\n ', body, flush=True)
    if order:
        first = c.execute(f'select "{names[0]}" from read_parquet(\'{out}\', file_row_number=true) order by file_row_number').fetchall(); had = [x[0] for x in first if x[0] is not None]
        if had != sorted(had) or None in [x[0] for x in first[:len(had)]]: bad += 1; print('ORDER', limit, body, flush=True)
print(f'{N} queries, {spilled} spilled, {errs} errors, {bad} wrong'); shutil.rmtree(D)
