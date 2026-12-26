"""merge_sources.py BIN [SEED [N]]: MERGE, INSERT .. ON CONFLICT, INSERT OVERWRITE, UPDATE .. FROM, DELETE .. USING, CTAS and COPY from many kinds of source against DuckDB.

Iceberg tables in a folder, in one or many files, with a key and without, partitioned or not, are changed N times from Parquet files and from the table itself, through windows
in the order of the file or not, QUALIFY, groupings (also two of one table, which share a scan), ROLLUP, arg_max, DISTINCT, every kind of join, set
operations, LIMIT, recursive queries and unnest, one of them often below another. The table must then hold what DuckDB's does, RETURNING must give the same rows,
and a file that COPY wrote as Parquet, CSV or JSON must read as DuckDB's rows. Sources with an id twice are left out, as DuckDB takes either
row and iceblood refuses. DuckDB has no INSERT OVERWRITE: what the table must hold after it is put together there from the source and the partitions that
stay, and a statement that would leave a key twice or no key must be refused."""
import random, subprocess, sys, tempfile
import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 60
rng = random.Random(seed)
con = duckdb.connect()
folder = tempfile.TemporaryDirectory(prefix='iceblood-merges-')
F = [f'{folder.name}/s{i}.parquet' for i in range(3)]
for i, path in enumerate(F):
    con.execute(f"""copy (select (hash(i + {seed + i * 100}) % {rng.choice([80, 900, 6000])})::int id, (hash(i * 3 + {i}) % 9)::int g, i::int v, 'n' || hash(i) % 50 s
        from range({rng.choice([100, 3000, 9000])}) r(i)) to '{path}' (row_group_size {rng.choice([700, 100000])})""")


def ours(text):
    ran = subprocess.run([binary, '--no-init', '--folder', f'{folder.name}/lake', '--mode', 'tabs', '--workers', str(rng.choice([1, 4])), text], capture_output=True, text=True, timeout=120)
    if ran.returncode:
        return None, ran.stderr[:300]
    return sorted(line.split('\t') for line in ran.stdout.split('\n')[1:-1]), ''


def theirs(text):
    try:
        return sorted(['NULL' if v is None else str(v) for v in row] for row in con.execute(text).fetchall()), ''
    except duckdb.Error as e:
        return None, str(e)[:300]


def once(x):
    """The rows of `x`, a file or a table, with each id once."""
    return rng.choice([lambda: f'(select id, max(g) g, max(v) v, min(s) s from {x} group by id)',
                       lambda: f'(select id, arg_max(g, v) g, max(v) v, arg_max(s, v) s from {x} group by id)' if x[0] == "'" else once(x),
                       lambda: f'(select id, g, v, s from {x} qualify row_number() over (partition by id order by v desc, g, s) = 1)',
                       lambda: f'(select distinct on (id) id, g, v, s from {x} order by id, v, g, s)'])()


def rows(x, y):
    """Rows of id, g, v, s made of those of `x`, which has each id once, and `y`."""
    return rng.choice([
        lambda: f'(select n::int id, g, v, s from (select *, row_number() over () n from {y}))' if y[0] == "'" else x,
        lambda: f'(select n::int id, g, v, s from (select *, row_number() over (order by v, id, g, s) n from {y}) where n % 3 = 1)',
        lambda: f'(select id, g, n::int v, s from (select *, row_number() over (order by id) n from {x}))',
        lambda: f"(select id, g, coalesce(lag(v) over (partition by g order by id), -5) v, first_value(s) over (order by id rows 3 preceding) s from {x})",
        lambda: f'(select id, g, (v + sum(v) over (partition by g order by id))::int v, s from {x})',
        lambda: f'(select x.id, x.g, y.v, x.s from {x} x join (select id, max(v) v from {y} group by id) y using (id))',
        lambda: f'(select x.id, x.g, x.v, y.s from {x} x left join (select id, min(s) s from {y} group by id) y on x.id = y.id)',
        lambda: f'(select id, x.g, y.v, coalesce(x.s, y.s) s from {x} x full join (select id, max(v) v, min(s) s from {y} group by id) y using (id) where id % 5 > 0)',
        lambda: f'(select p.id, p.g, q.v, p.s from (select id, max(g) g, min(s) s from {y} group by id) p join (select id, max(v)::int v from {y} where g > 1 group by id) q on p.id = q.id and p.g < q.v)',
        lambda: f'(select id, g, v, s from {x} where {rng.choice(["", "not "])}exists (select 1 from {y} y where y.id = x.id and y.g <> x.g))'.replace(f'{x} where', f'{x} x where'),
        lambda: f'(select id, g, v, s from {x} where id in (select id from {y} where g = 2))',
        lambda: f'(select x.id, x.g, (select max(y.v) from {y} y where y.g = x.g and y.v < x.v) v, x.s from {x} x)',
        lambda: f'(select x.id, x.g, m::int v, x.s from {x} x cross join lateral (select count(*) m from {y} y where y.id = x.id) z where x.g > 2)',
        lambda: f'(select x.id, x.g, y.v, x.s from {x} x asof {rng.choice(["", "left "])}join (select distinct g, v from {y}) y on x.g = y.g and x.v >= y.v where x.g < 7)',
        lambda: f'(select id, g, v, s from {x} order by {rng.choice(["id", "v desc, id", "s, id"])} limit {rng.choice([1, 50, 700])}{rng.choice(["", " offset 20"])})',
        lambda: f'(select id, max(g) g, max(v) v, min(s) s from (select id, g, v, s from {x} union all select id, g, v, s from {y} where g < 4) group by id)',
        lambda: f'(select id, 1 g, count(*)::int v, null s from (select id from {x} {rng.choice(["except", "intersect", "union", "except all"])} select id from {y} where g > 3) group by id)',
        lambda: f"(select coalesce(g, 100)::int id, grouping(g)::int g, sum(v)::int v, max(s) s from {y} where v is not null group by rollup (g))",
        lambda: f'(select u::int id, g, max(v) v, min(s) s from (select g, v, s, unnest([id, id + 1]) u from {x}) group by u, g qualify row_number() over (partition by u order by g) = 1)',
        lambda: f'(with recursive r as (select 1 i union all select i + 1 from r where i < 60) select r.i id, x.g, x.v, x.s from r left join {x} x on x.id = r.i)',
        lambda: f"(select g::int id, coalesce(a, 0)::int g, b::int v, 'p' s from (pivot (select g % 7 g, v, case when v % 2 = 0 then 'a' else 'b' end c from {y} where g is not null and v is not null) on c in ('a', 'b') using sum(v) group by g))",
        lambda: f"(select id, max(case when k = 'g' then n end) g, max(case when k = 'v' then n end) v, 'u' s from (unpivot (select id, g, v from {x}) on g, v into name k value n) group by id)",
        lambda: f'(select x.id, x.g, count(*)::int v, min(x.s) s from {x} x join (select distinct g, v % 50 w from {y} where v < 400) y on x.g < y.g and x.v % 50 >= y.w group by x.id, x.g)',
        lambda: f'(select g::int id, count(distinct id)::int g, median(v)::int v, min(s) s from {y} where g is not null group by g)',
        lambda: f"(select id, g, quantile_disc(v, 0.4) over (partition by g order by id rows between 6 preceding and 1 following)::int v, last_value(s) over (partition by g order by id rows between unbounded preceding and unbounded following) s from {x})",
        lambda: f"(select id, max(e)::varchar::int g, count(*)::int v, min(e)::varchar s from (select id, (coalesce(g, 0) % 3)::varchar::enum ('2', '0', '1') e from {y}) group by id)",
        lambda: f'(with q as materialized (select * from {x}) select a.id, a.g, b.v, a.s from q a join q b on a.id = b.id where a.g in (select g from q where v > 50))',
        lambda: f'(select id, g, v, s from (select *, rank() over (partition by g order by v desc, id) r, dense_rank() over (order by g) d, sum(v) over (partition by g order by id rows 2 preceding) w from {x}) where r <= 9 and d < 8)',
        lambda: f"(select id, length(string_agg(s, ',' order by v, s))::int g, len(list(v))::int v, max(s) s from {y} group by id)",
        lambda: f'(select x.id, y.g, x.v, y.s from {x} x left join (select id, arg_max(g, v) g, arg_max(s, v) s from {y} where v is not null group by id) y on x.id = y.id)' if y[0] == "'" else x,
        lambda: f'(select id, g, v, s from {x} where v > (select avg(v) from {y}) or g = any (select g from {y} where v < 5))',
        lambda: f'(select x.id, x.g, x.v, x.s from {x} x anti join {y} y on x.id = y.id + 1)',
        lambda: f"(select x.id, x.g, sum(y.v)::int v, min(x.s) s from {x} x join {y} y on y.v between x.v - 20 and x.v group by x.id, x.g)",
        lambda: f"(select x.id, x.g, (select count(*) from {y} y where y.v <= x.v and y.g = x.g)::int v, x.s from {x} x)",
        lambda: f"(select id, max(u)::int g, count(*)::int v, 'r' s from (select id, unnest([g, v, 3, null]) u from {y}) group by id)",
        lambda: f"(select id, max(t.k)::int g, sum(coalesce(v, 0) * t.k)::int v, min(s) s from {y}, (values (1), (2), (5)) t(k) group by id)",
        lambda: f"(select distinct x.id, x.g, x.v, x.s from {x} x join {y} y on x.g = y.g)",
        lambda: f"(select x.id, max(y.g) g, max(y.v) v, min(y.s) s from {x} x join {y} y on x.g = y.g group by x.id)",
        lambda: f"(select id, g, v, s from (select *, row_number() over (partition by g order by v desc, id) r from {x}) where r <= 3)",
        lambda: f"(select distinct on (g) id, g, v, s from {x} order by g, v desc, id)",
        lambda: f"(select x.id, x.g, l.v, l.s from {x} x left join lateral (select v, s from {y} y where y.g = x.g order by v desc, id limit 1) l on true)",
        lambda: f"(select g::int id, len(list(distinct v))::int g, list_sum(max(v, 3))::int v, min(s) s from {y} where g is not null group by g)",
        lambda: f"(select min(id)::int id, max(g) g, min(v) v, max(s) s from {x})",
        lambda: f"(select id, g, v, s from {x} where s collate nocase >= 'M' order by s collate nocase, id limit 40)",
        lambda: x,
    ])()


def source(t):
    """Rows of id, g, v, s, with each id once unless they are those of `t`."""
    x, y = (rng.choice([f"'{rng.choice(F)}'"] * 3 + [t]) for _ in range(2))
    if x == t and rng.random() < .3:
        return f'(select id, g, v + 1 v, s from {t} where g % 3 = 1)'
    out = rows(once(x), y)
    return rows(out, y) if rng.random() < .35 else out


def change(t, keyed):
    u = source(t)
    try:
        if con.execute(f'select count(*) > count(distinct id) from {u} u where id is not null').fetchone()[0]:
            return None
    except duckdb.Error:
        pass
    back = rng.choice(['', '', ' returning id, g, v, s'])
    kind = rng.randrange(8 if keyed else 7)
    if rng.random() < .2:
        return f'insert overwrite {t} (id, g, v, s) select id, g, v, s from {u} u' + back
    if kind < 3:
        on = rng.choice(['a.id = u.id', 'a.id = u.id', 'a.id = u.id and a.g = u.g', 'a.id = u.id and a.v < u.v'])
        with_ = [rng.choice(['when matched then update set v = u.v, s = u.s', 'when matched and u.v % 2 = 0 then update set g = u.g when matched and a.g = 3 then delete',
                             'when matched then delete', 'when matched and a.v > u.v then update set v = a.v + u.v', 'when matched then do nothing'])]
        if not (keyed and on != 'a.id = u.id') and rng.random() < .7:
            with_.append(rng.choice(['when not matched then insert (id, g, v, s) values (u.id, u.g, u.v, u.s)', 'when not matched and u.g > 4 then insert (id, v) values (u.id, u.v)']))
        if rng.random() < .3:
            with_.append(rng.choice(['when not matched by source and a.g = 2 then delete', 'when not matched by source then update set v = -1']))
        rng.random() < .3 and with_.reverse()
        return f'merge into {t} a using {u} u on {on} {" ".join(with_)}'
    if kind == 5:
        return f'create or replace table made as select id, g, v, s from {u} u'
    if kind == 6:
        return f"copy (select id, g, v, s from {u} u) to '{folder.name}/WHO.{rng.choice(['parquet', 'csv', 'json'])}'"
    if kind == 3:
        return f'update {t} a set v = u.v, g = coalesce(u.g, a.g) from {u} u where a.id = u.id' + rng.choice(['', ' and u.v % 3 = 0'])
    if kind == 4:
        return f'delete from {t} a using {u} u where a.id = u.id and u.g = {rng.randrange(9)}'
    return f'insert into {t} (id, g, v, s) select id, g, v, s from {u} u ' + rng.choice(['on conflict (id) do update set v = excluded.v, s = excluded.s', 'on conflict (id) do nothing', 'on conflict (id) do update set v = excluded.v + 1 where excluded.g > 3']) + back


def overwritten(q, t, keyed, spot, dynamic):
    """Does INSERT OVERWRITE `q` in DuckDB, whose table `t` is partitioned by the expression `spot` if there is one. What RETURNING gives, or an error."""
    text, _, back = q.partition(' returning ')
    try:
        con.execute('create or replace temp table came (id int, g int, v int, s varchar)')
        con.execute('insert into came ' + text[text.index(') select') + 2:])
        con.execute('create or replace temp table then_ as from came')
        if dynamic and spot:
            con.execute(f'insert into then_ select id, g, v, s from {t} where not exists (from came where {spot.replace("x.", "came.")} is not distinct from {spot.replace("x.", t + ".")})')
        elif dynamic and not con.execute('select count(*) from came').fetchone()[0]:
            con.execute(f'insert into then_ select id, g, v, s from {t}')
        if keyed and con.execute('select count(*) > count(distinct id) from then_').fetchone()[0]:
            return None, 'a key twice, or none'
        con.execute(f'delete from {t}')
        con.execute(f'insert into {t} from then_')
        return theirs('from came') if back else ([], '')
    except duckdb.Error as e:
        return None, str(e)[:300]


bad = same = refused = over = 0
for r in range(rounds):
    if r % 6 == 0:
        t, keyed = f't{r}', rng.random() < .5
        make = [f'create table {t} (id int{" primary key" if keyed else ""}, g int, v int, s varchar)']
        by, spot = rng.choice([('', '')] * 3 + [('g', 'x.g'), ('truncate(1000, v)', 'floor(x.v / 1000)'), ('g, truncate(4000, v)', '(x.g, floor(x.v / 4000))')])
        for part in range(rng.choice([1, 1, 3])):
            make.append(f"insert into {t} select id, max(g), max(v), min(s) from '{F[0]}' where id % 3 = {part} group by id" + ('' if rng.random() < .7 else ' order by id'))
        for q in make:
            a, b = ours(q + (f' partitioned by ({by})' if by and q.startswith('create') else ''))[1], theirs(q)[1]
            assert not a and not b, (q, a, b)
    q = change(t, keyed)
    if q is None:
        continue
    if q.startswith('insert overwrite'):
        dynamic = rng.random() < .6
        (a, x), (b, y) = ours(("set iceberg_partition_overwrite_mode = 'dynamic'; " if dynamic else '') + q), overwritten(q, t, keyed, spot, dynamic)
        over += 1
        q += f' -- {"dynamic" if dynamic else "static"}, partitioned by ({by})'
    else:
        (a, x), (b, y) = ours(q.replace('/WHO.', '/ours.')), theirs(q.replace('/WHO.', '/theirs.'))
    if a is None and b is None and ours(f'select id, g, v, s from {t}')[0] == theirs(f'select id, g, v, s from {t}')[0]:
        refused += 1
        continue
    look = f'select id, g, v, s from {"made" if q.startswith("create") else t}'
    c, d = ours(look)[0], theirs(look)[0]
    if q.startswith('copy') and a is not None and b is not None:
        name = q.rsplit("'", 2)[1]
        read = 'select id::bigint, g::bigint, v::bigint, s::varchar from ' + ("read_csv('%s', header = true, columns = {id: 'int', g: 'int', v: 'int', s: 'varchar'})" if name.endswith('csv') else "read_json('%s', columns = {id: 'int', g: 'int', v: 'int', s: 'varchar'})" if name.endswith('json') else "'%s'")
        c, d = (theirs(read % name.replace('/WHO.', f'/{who}.'))[0] for who in ('ours', 'theirs'))
    if a is None or b is None or c != d or 'returning' in q and a != b:
        bad += 1
        print('BAD', q, '\n  ours  ', x or a[:3], len(c), [z for z in c if z not in d][:3], '\n  DuckDB', y or b[:3], len(d), [z for z in d if z not in c][:3], flush=True)
        con.execute(f'delete from {t}')
        con.execute(f"insert into {t} select id::int, g::int, v::int, s from (values {', '.join('(' + ', '.join('NULL' if v == 'NULL' else repr(v) for v in z) + ')' for z in c) or '(null, null, null, null)'}) x(id, g, v, s) where id is not null")
    else:
        same += 1
print(f'{seed}: {rounds} changes, {same} the same, {refused} refused by both, {over} overwrote, {bad} bad')
sys.exit(bad > 0)
