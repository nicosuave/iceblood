"""Secure views whose hidden rows make expressions fail, read in many ways, against a table with the view's rows: the answers have to be the same, and no plan
or error may show what the view reads. In a folder, or in the REST catalog of ICEBERG_CATALOG_URI. Needs no other engine:
python3 tests/writes/secure_views.py BIN SEED [N] [OPTIONS]"""
import csv, io, os, random, subprocess, sys, tempfile

BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 150, sys.argv[4:]
R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-secure-')
os.mkdir(T.name + '/lake')
CATALOG = 'ICEBERG_CATALOG_URI' in os.environ
bad = 0


def run(q, *more):
    p = subprocess.run([BIN, '--no-init', *([] if CATALOG else ['--folder', T.name + '/lake']), *OPTS, *more, q], capture_output=True, text=True, timeout=120)
    if p.returncode: return p.stderr.strip()
    return sorted(r for r in csv.reader(io.StringIO(p.stdout)) if r and not r[0].startswith('time_us'))


# Every hidden row (no 'open') has a 0, a text that is no number, a date that is none, or a number that overflows.
ROWS = C([60, 5000, 200_000])
print('rows', ROWS)
MADE = f"""create table hush_t as select i::int id, (i % 7)::int g, case when i % 3 = 1 then 0 else i % 5 + 1 end::int denom, case when i % 3 = 1 then 'psst' || i % 50 else (i % 90)::varchar end txt,
    case when i % 3 = 1 then 9223372036854775807 else i end::bigint big, case when i % 3 = 1 then 'shut' else 'open' end hush_state from range({ROWS}) r(i)"""
INSIDE = ["hush_state = 'open'", "id % 3 <> 1", "hush_state in ('open', 'other')", "hush_state = (select max(x) from (values ('open'), ('a')) hush_v(x))", "exists (select 1 from hush_k where hush_k.k = hush_t.id % 3)"]
COLS = 'id, g, denom, txt, big'
BODIES = [lambda: f'select {COLS} from hush_t where {C(INSIDE)}', lambda: f'with hush_c as (select * from hush_t) select {COLS} from hush_c where {C(INSIDE).replace("hush_t.", "hush_c.")}',
    lambda: f'select {COLS} from hush_t where {C(INSIDE)} union all select {COLS} from hush_t where false', lambda: f'select {COLS} from hush_t semi join hush_k on hush_k.k = hush_t.id % 3',
    lambda: f'select {COLS} from hush_t qualify row_number() over (partition by id order by id) = 1 and {C(INSIDE[:3])}', lambda: f'select distinct {COLS} from hush_t where {C(INSIDE)}',
    lambda: f'select id, max(g) g, min(denom) denom, max(txt) txt, sum(big)::bigint big from hush_t group by id, hush_state having {C(INSIDE[:3])}', lambda: f'select {COLS} from (select {COLS}, hush_state from hush_t) hush_t where {C(INSIDE)}']


def risky(p=''):
    """An expression that only the rows of the view can be asked."""
    return C([f'10 // {p}denom', f'{p}txt::int', f'({p}big + 1)::bigint % 11', f"case when {p}denom = 0 then error('leak ' || {p}txt) else {p}id % 4 end", f"case when {p}txt like 'psst%' then error({p}txt) else {p}g end", f"length(repeat({p}txt, 2))::int % 5 + 5 // {p}denom"])


def ask(v):
    k = C(['g', 'id', 'denom'])
    return C([
        lambda: f'select id from {v} where {risky()} = {R.randrange(6)}', lambda: f'select id, {risky()} e from {v} where {risky()} > 1 and {risky()} < 8', lambda: f'select g, sum({risky()}) s, count(distinct {risky()}) n from {v} group by g',
        lambda: f'select {risky()} e, count(*) n from {v} group by 1', lambda: f'select a.id from {v} a join {v} b on a.id = b.id and {risky("a.")} = {risky("b.")}', lambda: f'select a.id, b.x from {v} a {C(["left", "full", "right", ""])} join (select x from range(12) r(x)) b on {risky("a.")} = b.x',
        lambda: f'select x from range(12) r(x) where {C(["", "not "])}exists (select 1 from {v} where {risky()} = x)', lambda: f'select x from range(12) r(x) where x {C(["", "not "])}in (select {risky()} from {v})',
        lambda: f'select x, (select count(*) from {v} where {risky()} = x) n from range(12) r(x)', lambda: f'select x, y from range(8) r(x), lateral (select max({risky()}) y from {v} where {k} = x) l',
        lambda: f'with c as (select *, {risky()} e from {v}) select a.id from c a join c b on a.id = b.id where a.e > 1 and b.e < 7', lambda: f'select id, sum({risky()}) over (partition by g order by id) s from {v} where {risky()} > 0',
        lambda: f'select id from {v} where {risky()} > 0 order by {risky()}, id limit 7', lambda: f'select id from (select * from {v} union all select * from {v}) where {risky()} > 2', lambda: f'select count(*) from {v} where {risky()} > 2 or {risky()} < 1',
        lambda: f'select max({risky()}) filter ({risky()} > 1) m, min(id) i, max(big) b, min(denom) d, count(*) n from {v}', lambda: f'select min(denom) d, max(big) b, min(txt) t from {v}', lambda: f'select id, x from {v}, unnest([{risky()}, 1]) u(x) where x > 2',
        lambda: f'select g, id from {v} where {risky()} > 1 qualify row_number() over (partition by g order by {risky()}, id) < 3', lambda: f'select a.id from {v} a asof join (select x from range(12) r(x)) b on {risky("a.")} >= b.x',
        lambda: f'select id from {v} where id = {R.randrange(60)} and {risky()} >= 0', lambda: f'select h.k, a.id from hush_k h join {v} a on h.k = a.id % 3 and {risky("a.")} > 1 where a.id < 50', lambda: f'select * from {v} where id < 20 and {risky()} is not null'])()


body = C(BODIES)()
some = [f'create secure view shown as {body}', f'create secure view shown_twice as select * from shown where id >= 0', f'create view around as select * from shown', f"create secure view noted as {body}; comment on view noted is 'x'",
    f'create or replace view turned as {body}; create or replace secure view turned as {body}']
# Views in a folder can't be renamed.
if CATALOG: some.append(f'create secure view renamed as {body}; alter view renamed rename to moved')
made = run('; '.join(['create table hush_k as select x k from (values (0), (2)) v(x)', MADE, *some, 'create table plain as select * from shown']))
if isinstance(made, str): sys.exit(f'{made}\n{body}')
print(body)
tried = 0
for _ in range(N):
    at = R.getstate(); v = C(['shown', 'shown', 'shown_twice', 'around', 'noted', 'turned'] + ['moved'] * CATALOG)
    state = R.getstate(); q = ask(v); R.setstate(state); want = run(ask('plain')); got = run(q)
    if isinstance(want, str): print('REFUSED', want[:200], q); continue
    tried += 1
    if got != want:
        bad += 1; print('BAD', q, '\n   got ', str(got)[:300], '\n   want', str(want)[:300], flush=True)
    for how in ('explain ', 'explain analyze ', 'explain (analyze, format json) ') if R.random() < .3 else ():
        told = str(run(how + q)).lower()
        if 'hush' in told.replace('hush_k', '') and 'hush_k' not in q or 'hush_t' in told or 'hush_state' in told or 'shut' in told: bad += 1; print('SHOWN', how, q, '\n   ', told[:600], flush=True)
print(f'{SEED}: {tried} queries, {bad} bad')
sys.exit(bad > 0)
