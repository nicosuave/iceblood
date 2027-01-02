"""N Iceberg tables under random changes: rows on several branches, columns (ADD with and without a default, DROP, RENAME, TYPE, SET and
DROP NOT NULL), rollbacks, fast-forwards, branches and tags of old snapshots, compactions, and transactions. A model in Python keeps the rows
of every snapshot by column id. After each step every branch, a random snapshot and a random tag have to give the model's rows, and a change
has to be refused where the model says so: a snapshot with nulls may not come back under NOT NULL. schema_changes.py ICEBLOOD [SEED [N [STEPS]]]"""
import collections, copy, json, math, random, shutil, subprocess, sys, tempfile
B, seed, N, STEPS = sys.argv[1], *(int(a) for a in sys.argv[2:] + ['1', '6', '30'][len(sys.argv) - 2:]); R = random.Random(seed); C = R.choice; st = collections.Counter(); bad = 0
def run(q, *o):
    p = subprocess.run([B, '--no-init', '--folder', T, '--mode', 'json', *o, q], capture_output=True, text=True, timeout=60); return (p.stdout if not p.returncode else None), p.stderr.strip()
def rows(q, *o):
    out, e = run(q, *o)
    if out is None: return e
    out = out.strip(); dec = json.JSONDecoder(); i = 0; last = []
    while i < len(out):
        v, i = dec.raw_decode(out, i)
        last = v if isinstance(v, list) else last + [v]
        while i < len(out) and out[i] in ' \n\r\t': i += 1
    return last
val = lambda: C([None, *range(-5, 30)]); lit = lambda v: 'null' if v is None else str(v)
class M: pass
def get(r, c): return r.get(c['id'], c['init'])
def shown(rs, cols): return sorted(([get(r, c) for c in cols] for r in rs), key=repr)
def pred(cols):
    c = C(cols); k = C([2, 3, 7]); j = R.randrange(k); x = R.randrange(-5, 30); f = C([0, 0, 1, 2, 3, 4]); n = c['name']
    return [(f"{n} % {k} = {j}", lambda r: get(r, c) is not None and math.fmod(get(r, c), k) == j), (f"{n} is null", lambda r: get(r, c) is None), (f"{n} is not null", lambda r: get(r, c) is not None), (f"{n} > {x}", lambda r: get(r, c) is not None and get(r, c) > x), (f"{n} is distinct from {x}", lambda r: get(r, c) != x)][f]
def where(m, br): return 't' if br == 'main' else f't.branch_{br}'
def dml(m, br):
    rs = copy.deepcopy(m.snaps[m.refs[br]][0]) if m.refs.get(br) else []; t = where(m, br); cols = m.cols; k = R.randrange(6)
    if k <= 2:
        new = [{c['id']: (val() if not c['nn'] or R.random() < .03 else R.randrange(30)) for c in cols} for _ in range(C([1, 3, 40]))]; q = f"insert into {t} values {', '.join('(' + ', '.join(lit(r[c['id']]) for c in cols) + ')' for r in new)}"; ok = all(not c['nn'] or r[c['id']] is not None for r in new for c in cols); return q, rs + new, ok
    p, f = pred(cols)
    if k == 3: return f"delete from {t} where {p}", [r for r in rs if not f(r)], True
    c = C(cols)
    if k == 4:
        v = val(); hit = [r for r in rs if f(r)]; ok = not (hit and v is None and c['nn'])
        for r in hit: r.update({x['id']: get(r, x) for x in cols}); r[c['id']] = v
        return f"update {t} set {c['name']} = {lit(v)} where {p}", rs, ok
    a = cols[0]; v = R.randrange(30); hit = [r for r in rs if get(r, a) == v]
    for r in hit: r.update({x['id']: get(r, x) for x in cols}); r[c['id']] = 7
    if not hit: rs.append({x['id']: 7 if x is not a else v for x in cols})
    return f"merge into {t} using (select {v} k) s on {t.replace('.', '.')}.{a['name']} = s.k when matched then update set {c['name']} = 7 when not matched then insert values ({', '.join('7' if x is not a else 's.k' for x in cols)})".replace(f"into {t} using", f"into {t} z using").replace(f"{t}.{a['name']} = s.k", f"z.{a['name']} = s.k"), rs, True
def refs():
    r = rows("select name, type, snapshot_id::varchar s from t.refs"); return {x['name']: x['s'] for x in r} if isinstance(r, list) else r
def fail(*a):
    global bad; a = [x if not isinstance(x, str) or len(x) < 500 else x[:300] + ' .. ' + x[-180:] for x in a]; bad += 1; print('BAD', *a, '\n   log:', '; '.join(l if len(l) < 200 else l[:90] + ' .. ' + l[-90:] for l in LOG[-14:]), flush=True)
def check(m):
    want = {}; ok = True
    for br in [b for b in m.branches if m.refs.get(b)]:
        rs = m.snaps[m.refs[br]][0]; t = where(m, br); p, f = pred(m.cols); c = C(m.cols); o = C([[], ['--workers', '1']]); n = ', '.join(x['name'] for x in m.cols)
        for q, w in [(f"select {n} from {t}", shown(rs, m.cols)), (f"select {n} from {t} where {p}", shown([r for r in rs if f(r)], m.cols)), (f"select count(*) a, count({c['name']}) b, min({c['name']}) c, max({c['name']}) d from {t} where {C(['true', p])}", None)]:
            g = rows(q, *o)
            if w is None:
                z = [r for r in rs if 'where true' in q or f(r)]; y = [get(r, c) for r in z if get(r, c) is not None]; w = [[len(z), len(y), min(y, default=None), max(y, default=None)]]
            if not isinstance(g, list) or sorted((list(r.values()) for r in g), key=repr) != w: fail(seed, i, q, '\n  got', len(g) if isinstance(g, list) else g, str(g)[:300], '\n want', len(w), str(w)[:300], [(x['name'], x['nn'], x['init']) for x in m.cols]); ok = False
            else: st['reads'] += 1
    s = C(list(m.snaps)); rs, cols = m.snaps[s]; tag = C([t for t in m.refs if t not in m.branches] or [None])
    for q, (rs, cols) in [(f"select * from t version as of {s}", m.snaps[s])] + ([(f"select * from t version as of '{tag}'", m.snaps[m.refs[tag]])] if tag else []):
        g = rows(q); w = shown(rs, cols)
        if not isinstance(g, list) or sorted((list(r.values()) for r in g), key=repr) != w or g and list(g[0]) != [c['name'] for c in cols]: fail(seed, i, q, '\n  got', str(g)[:400], '\n want', str(w)[:400], [c['name'] for c in cols]); ok = False
        else: st['old reads'] += 1
    return ok
def step(m):
    k = R.random(); old = copy.deepcopy(m); cid = lambda: m.next
    def apply(q, why=None):
        LOG.append(q); return run(q)
    if k < .5 or not m.snaps:
        br = C(m.branches) if m.snaps else 'main'; q, rs, ok = dml(m, br); tx = R.random(); qs = [q]; oks = ok
        if tx < .3 and ok and br == 'main':
            # more statements in one transaction: the model goes through its own steps
            m.snaps['tmp'] = (rs, m.cols); had = m.refs.get(br); m.refs[br] = 'tmp'
            for _ in range(C([1, 2])):
                q2, rs2, ok2 = dml(m, br); qs.append(q2); oks = ok2
                if not ok2: break
                rs = rs2; m.snaps['tmp'] = (rs, m.cols)
            del m.snaps['tmp']; m.refs[br] = had
            if had is None: del m.refs[br]
            back = R.random() < .25; q = 'begin; ' + '; '.join(qs) + ('; rollback' if back else '; commit')
            if back and oks: rs = m.snaps[had][0] if had else []
        out, e = apply(q)
        if (out is not None) != oks: fail(seed, i, 'taken' if out is not None else 'refused', q, e); return False
        st['changes' if oks else 'refused'] += 1
        if oks:
            r = refs(); s = r.get(br)
            if s and s not in m.snaps: m.snaps[s] = (rs, copy.deepcopy(m.cols)); 
            elif shown(rs, m.cols) != (shown(m.snaps[s][0], m.cols) if s else []): fail(seed, i, 'no new snapshot', q); return False
            if s: m.refs[br] = s
        return True
    cur = m.snaps[m.refs['main']][0] if m.refs.get('main') else []; k = R.randrange(13); c = C(m.cols); nul = lambda rs, cc: any(get(r, cc) is None for r in rs); need = [x for x in m.cols if x['nn']]
    if k == 0:
        m.next += 1; d = C([None, None, 5]); nn = R.random() < .3; any_rows = any(m.snaps[m.refs[b]][0] for b in m.branches if m.refs.get(b)); new = m.new = dict(id=m.next, name=f'c{m.next}', nn=nn, init=d if "= 3)" in LOG[0] else None)
        q = f"alter table t add column c{m.next} int{f' default {d}' if d else ''}{' not null' if nn else ''}"; ok = None if nn and not d and not any_rows else None if nn and d and len(m.branches) > 1 else not (nn and not d); act = lambda: m.cols.append(new)
    elif k == 1 and len(m.cols) > 2: q = f"alter table t drop column {c['name']}"; ok = None; act = lambda: m.cols.remove(c)
    elif k == 2:
        m.names += 1; n = C([f'n{m.names}', *m.gone]); q = f"alter table t rename column {c['name']} to {n}"; ok = None if n == c['name'] else n not in [x['name'] for x in m.cols]; act = lambda: (m.gone.append(c['name']), c.update(name=n))
    elif k == 3: q = f"alter table t alter column {c['name']} type bigint"; ok = True; act = lambda: None
    elif k in (4, 5): q = f"alter table t alter column {c['name']} set not null"; ok = not any(nul(m.snaps[m.refs[b]][0], c) for b in m.branches if m.refs.get(b)); act = lambda: c.update(nn=True)
    elif k == 6: q = f"alter table t alter column {c['name']} drop not null"; ok = True; act = lambda: c.update(nn=False)
    elif k in (7, 8):
        s = C(list(m.snaps)); ok = None if k == 7 else not any(nul(m.snaps[s][0], x) for x in need); q = f"call {C(['set_current_snapshot'])}('t', {s})" if k == 8 else f"call rollback_to_snapshot('t', {s})"; act = lambda: m.refs.update(main=s)
        if k == 7 and any(nul(m.snaps[s][0], x) for x in need): ok = False
    elif k == 9:
        m.names += 1; s = C([None, *m.snaps]); kind = C(['branch', 'branch', 'tag']); n = f'{kind[0]}{m.names}'; q = f"alter table t create {kind} {n}{f' as of version {s}' if s else ''}"; s = s or m.refs.get('main'); ok = None if not s else kind == 'tag' or not any(nul(m.snaps[s][0], x) for x in need)
        if kind == 'branch' and len(m.branches) > 3: return True
        act = lambda: (m.refs.update({n: s}), m.branches.append(n) if kind == 'branch' else None)
    elif k == 10 and len(m.branches) > 1: b = C(m.branches[1:]); q = f"call fast_forward('t', 'main', '{b}')"; ok = None; act = lambda: m.refs.update(main=m.refs[b])
    elif k == 11:
        b = C(m.branches); q = f"call rewrite_data_files('t'{f', branch => {chr(39)}{b}{chr(39)}' if b != 'main' else ''})"; out, e = apply(q); r = refs()
        if out is None: fail(seed, i, 'refused', q, e); return False
        if r.get(b) and r[b] not in m.snaps: m.snaps[r[b]] = (m.snaps[m.refs[b]][0], copy.deepcopy(m.cols)); m.refs[b] = r[b]; st['compacted'] += 1
        return True
    elif k == 12 and len(m.branches) > 1: b = C(m.branches[1:]); q = f"alter table t drop branch {b}"; ok = True; act = lambda: (m.refs.pop(b), m.branches.remove(b))
    else: return True
    out, e = apply(q)
    if ok is not None and (out is not None) != ok: fail(seed, i, 'taken' if out is not None else 'refused', q, e, [(x['name'], x['nn'], x['init']) for x in m.cols]); return False
    st[('taken ' if out is not None else 'refused ') + ' '.join(q.replace('call ', '').split('(')[0].split()[2:3] or [q.split('(')[0]])] += 1
    if out is not None:
        act(); r = refs()
        if k == 0 and d and r.get('main') != m.refs.get('main'):
            # without initial defaults (format 2) the rows of main are written again
            m.snaps[r['main']] = ([{**x, new['id']: d} for x in cur], copy.deepcopy(m.cols)); m.refs['main'] = r['main']; new['init'] = None; st['rewritten'] += 1
        if {a: b for a, b in r.items()} != {a: b for a, b in m.refs.items() if b}: 
            # a refused or impossible fast-forward says so, anything else has to agree with the model
            fail(seed, i, 'refs', q, r, m.refs); return False
    return True
for i in range(N):
    T = tempfile.mkdtemp(prefix='br-'); m = M(); m.next = 3; m.names = 0; m.gone = []; m.cols = [dict(id=j, name=n, nn=False, init=None) for j, n in enumerate('abc', 1)]; m.snaps = {}; m.refs = {}; m.branches = ['main']
    LOG = ["create table t (a int, b int, c int)" + C(['', '', ' partitioned by (bucket(3, b))', ' partitioned by (truncate(10, c))']) + C(['', " with ('format-version' = 2)", " with ('format-version' = 3)", " with ('write.delete.mode' = 'copy-on-write', 'write.update.mode' = 'copy-on-write')"])]; out, e = run(LOG[0])
    if out is None: print('create', e); LOG[0] = "create table t (a int, b int, c int)"; run(LOG[0])
    for s in range(STEPS):
        if not step(m) or not (not m.snaps or check(m)): break
    shutil.rmtree(T)
print(f'seed {seed}: {dict(st)}, {bad} bad')
sys.exit(bad > 0)
