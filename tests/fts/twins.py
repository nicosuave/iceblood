# twins.py BIN SEED ROUNDS [ROWS]: a table with text and IVF indexes beside a twin without any. Both get the same random inserts, deletes, updates
# and compactions, and the first REINDEX at random. Rankings (sums, weights, filters, offsets), filters of words and fuse(..) have to agree row by
# row, vector searches have to give valid rows, the right distances, and nearly all of the nearest.
import sys, random, subprocess, tempfile, collections, csv, io
B, S, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); BIG = int(sys.argv[4]) if len(sys.argv) > 4 else 6000; R = random.Random(S); C = R.choice; D = tempfile.mkdtemp(prefix='ix-'); st = collections.Counter(); bad = 0
V = ['w%d' % i for i in range(60)] + ['disk', 'disks', 'failure', 'failed', 'ssd', 'élan', 'É', '漢字', 'x-7', 'Disk']
def run(q, *o):
    open(D + '.sql', 'w').write(q); p = subprocess.run([B, '--no-init', '--folder', D, '--mode', 'csv', *o, '--file', D + '.sql'], capture_output=True, text=True, timeout=120)
    if p.returncode: return None, p.stderr
    return list(csv.reader(io.StringIO(p.stdout)))[1:], p.stderr
def words(n): return ' '.join(C(['rare%d' % R.randrange(5)]) if R.random() < .01 else R.choices(V, [1 / (i % 60 + 1) for i in range(len(V))])[0] for _ in range(n))
def text(p): return 'null' if R.random() < p else "''" if R.random() < .03 else repr(words(C([1, 3, 9, 40])))
def vec(p): 
    r = R.random()
    return 'null' if r < p else '[0,0,0,0,0,0,0,0]' if r < p + .01 else "['nan'::float,0,0,1,0,0,0,0]" if r < p + .012 else '[' + ','.join('%.2f' % (m + R.gauss(0, .5)) for m in C(MID)) + ']'
MID = [[R.gauss(0, 2) for _ in range(8)] for _ in range(6)]
nid = 0
def insert(n, pt, pv):
    # the command line takes 128 KB
    global nid; a = nid; nid += n
    return ', '.join(f"({i}, {C(['null', *range(7)])}, {text(pt)}, {text(.3)}, {vec(pv)})" for i in range(a, nid))
def both(s):
    for t in 'xy':
        r, e = run(s.replace('TT', t)); assert r is not None, (S, s[:300], e[:500])
both("create table TT (id int, g int, s varchar, title varchar, v float[8])" + C(['', ' partitioned by (g)'])); both('insert into TT values ' + insert(C([300, 2000, BIG]), .1, .1))
pos = C(['', ' with (positions = false)'])
for i in [f'create index on x using text (s){pos}', 'create index on x using text (title)', "create index on x using text (s) with (stemmer = 'english')", "create index on x using ivf (v)" + C(['', ' with (lists = 10)', ' with (vectors = false)'])]:
    r, e = run(i); assert r is not None, (S, i, e)
def pred():
    w = lambda c: f"{C(['hasAllTokens', 'hasAnyTokens', 'hasPhrase'])}({c}, '{words(C([1, 1, 2, 3]))}'{C(['', '', chr(44)+chr(39)+'english'+chr(39)])})"
    return C([lambda: w('s'), lambda: w('title'), lambda: f"{w('s')} {C(['and', 'or'])} {w(C(['s', 'title']))}", lambda: f"not {w('s')}", lambda: f"s like '%{words(1)}%'", lambda: f"title ilike '{words(1)}%'", lambda: f"hasTokenPrefix(s, '{C(['w1', 'rar', 'fail', 'di'])}')", lambda: f"hasTokenFuzzy(s, '{C(['rare1', 'falure', 'dsk'])}')",
              lambda: f"{w('s')} and g < 4", lambda: f"({w('s')} or g = 2) and title is not null", lambda: 's is null', lambda: f"{w('s')} is null", lambda: f"regexp_matches(s, '(rare{R.randrange(5)}|failu?re)')"])()
def score():
    q = C([words(1), words(2), words(3), 'rare1', 'rare2 disk', 'absent', '', 'rare3 absent']); a, b = f"bm25(s, '{q}')", f"bm25(title, '{q}')"; e = f"bm25(s, '{q}', 'english')"
    return C([a, a, b, e, f"{a} + {b}", f"bm25(title, '') + {a}", f"{a} + coalesce({b}, 0)", f"2 * {a} + 0.0 * {b}", f"bm25f([title, s], '{q}', [3, 1])", f"bm25f([s, title], '{q}')", f"coalesce({a}, 0) + {b}", f"{a} + g", f"{a} * nullif(g, 3)", f"{a} + {e}", f"case when title is null then null else {a} end", f"{a} + length(title)", f"nullif({a}, 0)", f"-{a}", f"{C([2.5, 0.001, 1e-300, 1e300])} * {a}", f"3 * {b} + {a}", f"{a} + 2 * ({b} + bm25(title, '{words(1)}'))", f"0.5 * {a} + bm25(s, '{words(2)}')", f"2 * bm25f([title, s], '{q}', [3, 1]) * {C([1, 0.5])}", f"{a} - {b}", f"{a} * {C([0, -1])}", f"{a} / {C([4, -2])}"])
def near(v, x): return f"list_distance({x}, {v})"
def check(q, *o):
    global bad; (a, e), (b, f) = run(q.replace('TT', 'x'), '--stats', *o), run(q.replace('TT', 'y'))
    st['index'] += 'index chose' in e or 'searched' in e
    if (a is None) != (b is None) or a is not None and a != b:
        if a and b and len(a) == len(b) and all(all(u == w or close(u, w) for u, w in zip(r, s)) for r, s in zip(a, b)): st['last digit'] += 1; return
        bad += 1; print('BAD', S, o, q, '\n indexed', a and (len(a), [(u, w) for u, w in zip(a, b or []) if u != w][:3]) or e[-300:], '\n   plain', b is None and f[-300:] or len(b), flush=True)
    else: st['same' if a is not None else 'refused'] += 1; st['rows'] += len(a or [])
def close(u, w):
    try: return abs(float(u) - float(w)) < 1e-9
    except ValueError: return False
hit = due = 0
for r in range(N):
    for _ in range(R.randint(0, 3)):
        s = C([lambda: 'insert into TT values ' + insert(C([1, 40, 300]), C([.1, .9, 1]), C([.05, .5, 1])), lambda: 'insert into TT values ' + insert(C([1, 40, 300]), .1, .1), lambda: f"delete from TT where id % {C([5, 40])} = {R.randrange(5)}", lambda: f"update TT set s = {text(.1)}, v = null where id % 97 = {R.randrange(97)}", lambda: f"update TT set v = {vec(0)} where id % 61 = {R.randrange(61)}",
               lambda: f"update TT set title = null where id % 30 = {R.randrange(30)}", lambda: f"delete from TT where id < {R.randrange(max(nid // 4, 1))}", lambda: 'COMPACT'])()
        if s == 'COMPACT':
            for t in 'xy':
                c, e = run(f"call rewrite_data_files('{t}')"); st['compact' if c is not None else 'no compact ' + e[:60]] += 1
        else: both(s); st['changes'] += 1
    for _ in range(C([0, 0, 1, 2])): c, e = run('reindex x'); st['reindex'] += 1; assert c is not None, (S, e)
    for _ in range(5):
        sc, w = score(), C(['', '', f' where {pred()}', f' where {pred()} and {pred()}', f" where hasAllTokens(s, '{words(2)}')", f" where hasAnyTokens(s, '{words(2)}') and not hasToken(s, '{words(1)}')", f' where g = 3 and id > {R.randrange(nid)}', ' where g < 5', ' where title is not null']); k = C(['1', '3', '10', '50', '5 offset 7', '20 offset 300', '3000']); d = C([' desc nulls last', ' desc nulls last', ' desc nulls first', ' nulls last', ' desc'])
        check(f"select id, round({sc}, 9) r from TT{w} order by {sc}{d}, id limit {k}", *C([[], ['--workers', '1'], ['--memory', '40']]))
        check(f"select count(*), sum(id), count(title), min(id) from TT where {pred()}")
    check(f"select id, s from TT where {pred()} order by id")
    fs = [f"(select id, {score()} as q from TT{C(['', ' where g < 5'])} order by q desc nulls last, id limit {C([5, 30])})" for _ in 'ab']
    check(f"select id, round(score, 9), round(first_score, 9), round(second_score, 9) from fuse({fs[0]}, {fs[1]}{C(['', chr(44)+' method => '+chr(39)+'rrf'+chr(39)])}) order by id")
    for _ in range(3):
        v = vec(0); v = v if 'nan' not in v else '[1,0,0,0,0,0,0,0]'; k = C([1, 5, 20]); w = C(['', ' and v is not null', ' and g = 3', ' and v is not null and g < 3', f' and {pred()}', ' and id % 50 = 7'])
        a, e = run(f"select id, approx_array_distance(v, {v}) d from x where true{w} order by d limit {k}", '--stats'); b, f = run(f"select id, array_distance(v, {v}::float[8]) d, v is null from y where true{w} order by d, id limit {k}")
        al, _ = run(f"select id, array_distance(v, {v}::float[8]) d from y where true{w}")
        if a is None or b is None: bad += 1; print('BAD vector', S, w, e[-300:], f[-300:]); continue
        truth = {i: d for i, d in al}; st['vectors'] += 1; ids = [i for i, _ in a]
        ok = len(a) == len(b) and len(set(ids)) == len(ids) and all(i in truth and (truth[i] == d or close(truth[i], d) or abs(float(truth[i]) - float(d)) < 1e-5 * max(1, float(d))) for i, d in a)
        if not ok: bad += 1; print('BAD vector', S, w, k, v, '\n indexed', len(a), a[:4], [(i, d, truth.get(i)) for i, d in a if truth.get(i) != d][:4], '\n   plain', len(b), b[:4], flush=True)
        far = float(b[-1][1]) if b and b[-1][1] not in ('NULL', 'nan', 'NaN', '') else None
        if far is not None: hit += sum(d not in ('NULL', '') and float(d) <= far + 1e-5 for _, d in a); due += len(b)
print(f'seed {S}: {dict(st)}, recall {hit}/{due}, {bad} bad'); subprocess.run(['rm', '-r', '--', D, D + '.sql'])
sys.exit(bad > 0 or hit < 0.9 * due)
