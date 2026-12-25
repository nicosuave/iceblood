"""wide_sides.py BIN SEED N: one side (or argument) past 64 bits and the other narrow, in joins by ranges, equality, IN, CASE, windows, unnest, positions, limits; against DuckDB.
Unions of DECIMAL(38, 0) and DECIMAL(38, 2) differ on purpose: DuckDB rounds to whole numbers there."""
import csv,io,random,subprocess,sys,duckdb
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(S); C=R.choice; db=duckdb.connect(); bad=ref=0; un={}
M='18446744073709551616'
def val(): # expressions of i that are wide in few, all or none of the rows; low words look small
    t=C(['hugeint','hugeint','decimal(38,0)','decimal(38,2)'])
    return C([f'(i::hugeint * {M} + i % 5)::{t}' if t!='decimal(38,2)' else f'(i::hugeint * {M} + i % 5)::decimal(38,2)', f'(case when i % 97 = 3 then i::hugeint * {M} + 2 else i % 9 end)::{t}', f'(i % 9)::{t}', f'(-i::hugeint * {M} + 1)::{t}', '(i % 9)::bigint', f'(case when i % 5 = 0 then null else i::hugeint * {M} end)::{t}'])
for _ in range(N):
    n,m=C([1,8,200,3000]),C([1,8,200,900]); a=f"(select i, i % 4 g, {val()} w from range({n}) r(i)) a"; b=f"(select i, i % 4 g, {val()} w from range({m}) r(i)) b"; op=C(['<','<=','>','>=','=','<>'])
    q=C([f"select count(*), sum(a.i), max(b.w) from {a} {C(['join','left join','full join'])} {b} on a.g = b.g and a.w {C(['<','>=','='])} b.w", f"select count(*), sum(a.i) from {a} join {b} on a.w {op} b.w", f"select count(*), sum(a.i) from {a} join {b} on a.w >= b.w and a.w < b.w + 3 ", f"select count(*), sum(a.i) from {a} join {b} on a.w between b.w and b.w + {M}",
      f"select count(*), sum(i) from {a} where w in (select w from {b})", f"select count(*), sum(i) from {a} where w not in (select w from {b} where w is not null)", f"select count(*), sum(i) from {a} where exists (select 1 from {b} where b.g = a.g and b.w {op} a.w)", f"select count(*), sum(i) from {a} where w {op} (select max(w) from {b})", f"select count(*), sum(i) from {a} where w {op} any (select w from {b})",
      f"select w, count(*), sum(i) from {a} group by w", f"select g, max(w), min(w), sum(w)::varchar, count(distinct w), arg_max(i, w), arg_min(w, i) from (select * from {a}) group by g", f"select i, rank() over (partition by g order by w), lag(w) over (order by i), max(w) over (order by i rows 2 preceding), first_value(w) over (partition by w % 3 order by i) from {a}",
      f"select i, w from {a} order by w desc nulls last, i limit 7", f"select distinct w from {a}", f"select w from {a} intersect select w from {b}", f"select w from {a} except all select w from {b}", f"select i, [w, 1][1], list_contains([w], 2), least(w, 5), greatest(w, 1), coalesce(w, 0), nullif(w, 2), w % 7, abs(w), sign(w), -w, w::varchar, w::double from {a} where w {op} {C(['2','0',M,'3.5'])}",
      f"select i, case w when 2 then 'two' when {M} then 'far' end, w in (1, 2, {M}), w between 1 and 3, w is not distinct from 2, try_cast(w as bigint), try_cast(w as int), try_cast(w as utinyint), w = 2, hash(w) = hash(2::hugeint) and w <> 2 from {a}", f"select count(*), sum(a.i) from {a} join {b} using (w)", f"select w, count(*) from (select w from {a} union all select w from {b}) group by w having w {op} 3",
      f"select a.i, (select count(*) from {b} where b.w {op} a.w) from {a} where a.i < 40", f"select a.i, (select b.i from {b} where b.w <= a.w order by b.w desc, b.i limit 1) from {a} where a.i < 40", f"select median(w)::double, quantile_disc(w, 0.3), mode(w % 3) from {a}", f"select try_cast(w as double), round(w, -1), w + 1, w - 1 from {a} where i < 50",
      f"select count(*), sum(a.i) from {a} semi join {b} on a.w {op} b.w and a.g = b.g", f"select g, bool_or(w > 3), count(*) filter (w < 4), string_agg(w::varchar, ',' order by w, i) from {a} where i < 60 group by g", f"select width_bucket(w::double, 0, 10, 5) from {a}" , f"select substring('abcdefgh', try_cast(w as int), 2), repeat('x', try_cast(w as int) % 5), chr(try_cast(w as int) % 50 + 60) from {a} where i < 90"])
    try: want=sorted(['NULL' if v is None else v for v in r] for r in db.execute(f"select columns(*)::varchar from ({q})").fetchall())
    except duckdb.Error: ref+=1; continue
    p=subprocess.run([B,'--no-init',f"select columns(*)::varchar from ({q})"],capture_output=True,text=True,timeout=60)
    if p.returncode: e=p.stderr.strip()[:90]; un[e]=un.get(e,0)+1; continue
    got=sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
    def near(x,y):
        try: return x==y or abs(float(x)-float(y))<=1e-12*abs(float(y)) and ('e' in x or 'e' in y)
        except ValueError: return False
    # What differs only by zeros after the point is that scale.
    trim=lambda rows: sorted([v.rstrip('0').rstrip('.') if '.' in v and v.lstrip('-').replace('.','').isdigit() else v for v in r] for r in rows)
    if ' union ' in q or ' intersect ' in q or ' except ' in q: got,want=trim(got),trim(want)
    if got!=want and not(len(got)==len(want) and all(near(x,y) for g,w in zip(got,want) for x,y in zip(g,w))):
        bad+=1; d=[i for i,(x,y) in enumerate(zip(got,want)) if x!=y][:1]; print('BAD',q,'\n  ',[got[i] for i in d],[want[i] for i in d],len(got),len(want)) if bad<12 else None
print(S,N,'refused',ref,'bad',bad); [print('  ',k,v) for k,v in un.items()]
