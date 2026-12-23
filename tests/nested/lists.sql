select [1,2,3,4,5][1:-:2], [1,2,3,4,5][:-:2], [1,2,3,4,5][5:1:-2],[1,2,3,4,5][:-:-1],[1,2,3,4,5][:2:2],[1,2,3,4,5][:2:-1],[1,2,3,4,5][2:-:-1],[1,2,3][1:2:-9223372036854775807],[1,2,3][1:3:9223372036854775807]
select list_slice([1,2,3,4,5],-2,-9,-1), list_slice([1,2,3,4,5],null,3,1), list_slice([1,2,3,4,5],0,0,-1), list_slice([1,2,3,4,5],3,0,-1), list_slice([1,2,3,4,5],3,-9,-1),list_slice([1,2,3,4,5],-1,1,-1)
select l,s,list_slice(l,a,b,s) from (values ([1,2,3],3,1,-1),([1,2,3],1,3,2),(null,1,3,2),([4,5,6],1,3,null)) t(l,a,b,s)
select [[1],[2,3],null,[]][1:-1:3], ['a','bb','c'][3:1:-1], [1.5,2.5][:-:-1], [[1],[2,3],null,[]][:-:-1]
select l[:b:s], l[a:-:s] from (values ([1,2,3],3,1,-1),([1,2,3],1,3,2)) t(l,a,b,s)
select [1,2][1:2:0]
select 'abc'[1:2:1]
select list_slice([1,2],1,2,s) from (values (0)) t(s)
select list_reverse([1,2,null]), list_reverse([]), list_reverse(null), flatten([[1,2],null,[3]]), flatten([]), flatten(null), flatten([null]), flatten([[[1]],[[2],[3]]]), flatten([['a'],['b',null]])
select flatten([1])
select unnest({'a':1,'b':'x'})
select unnest([[1,2],null,[],[3]],recursive:=true)
select unnest([[1,2],null,[],[3]],max_depth:=2), 7
select unnest([[[1,2]],[[3]]],max_depth:=2)
select unnest([{'a':1,'b':{'c':2,'d':[1,2]}},null],recursive:=true)
select unnest([{'a':1,'b':{'c':2}}],max_depth:=2)
select unnest([{'a':1,'b':{'c':2}}],max_depth:=3)
select unnest({'a':1,'b':{'c':2}},max_depth:=2)
select unnest([1,2],recursive:=false), unnest([[4,5],[6]],recursive:=true)
select unnest([{'a':1}],max_depth:=0)
select unnest([1],max_depth:=5)
select unnest(null,recursive:=true)
select unnest([[1],[2]],recursive:=true)+1
select s.*, 5 as z from (values ({'a':1,'b':2})) t(s)
select unnest(s) from (values ({'a':1,'b':2}),(null)) t(s) order by 1 desc
select unnest(max(s)) from (values ({'a':1,'b':2}),({'a':3,'b':1})) t(s)
select distinct unnest(s) from (values ({'a':1,'b':2}),({'a':1,'b':2})) t(s)
select a+1 from (select unnest(s) from (values ({'a':1,'b':2})) t(s))
select unnest({'a':1}), unnest([1,2]), 'k' z
select unnest({'a':1})+1
select * from unnest({'a':1})
select k, unnest(any_value(s)) from (values (1,{'a':1}),(1,{'a':1}),(2,null)) t(k,s) group by k order by k
select unnest(s), unnest(s) from (values ({'a':1})) t(s)
select unnest((select {'a':1,'b':[1]}))
with recursive t(n) as (select 1 union all (select n+1 from t where n<10 order by n desc limit 1)) select * from t
!with recursive t(n) as (select 1 union all select n+1 from t limit 5) select * from t
!with recursive t(n) as (select 1 union all select n+1 from t where n<9 order by n desc limit 3) select * from t
!with recursive t(n) as (select 1 union all select n+1 from t where n<9 order by 1 desc limit 3 offset 2) select sum(n),count(*) from t
!with recursive t(n) as ((select 1 union all select n+1 from t where n<9 order by n%3, n offset 7)) select * from t
!with recursive t(n) as (select 1 union select (n*2)%7 from t limit 2 offset 1) select * from t
!with recursive t(n,m) as (select 1,'a' union all select n+1,m||'b' from t limit 3) select m from t order by m desc
!with recursive t(n) as (select 1 union all select n+1 from t limit 0) select count(*) from t
!with recursive t(n) as (select 1 union all select n+1 from t limit 4) select a.n,b.n from t a join t b on a.n=b.n+1
!explain
select (select (select sum(x+o.a) from unnest(o.l) u(x)) from (values (1)) i(k)) from (values (1,[1,2]),(2,[])) o(a,l)
select a,(select count(*) from (values (1),(2),(null)) i(k) where exists(select 1 from unnest(o.l) u(x) where x=i.k)) from (values (1,[1,2]),(2,[]),(3,null),(4,[2,2])) o(a,l)
select a,(select sum((select count(*) from (values(1),(2)) z(q) where q<=o.a and q>i.k)) from (values (0),(1)) i(k)) from (values (1),(2),(null)) o(a)
select a,(select sum((select sum(x) from unnest(i.l) u(x) where x>o.a)) from (values (1,[1,2,5]),(2,[3]),(1,[7])) i(k,l) where i.k=o.a) from (values (1),(2),(3),(null)) o(a)
select a,(select x from (values (1),(5),(3)) t(x) where x>o.a order by x limit 1) from (values (1),(2),(5),(null)) o(a)
select a,(select x from (values (1),(5),(3)) t(x) where x>o.a order by x desc limit 1 offset 1) from (values (1),(2),(0),(null)) o(a)
select a,(select count(*)+o.a from (values (1),(5),(3)) t(x) where x>o.a) from (values (1),(2),(5),(null)) o(a)
select a,(select max(r) from (select row_number() over (order by x) r from (values (1),(5),(3)) t(x) where x>o.a) q) from (values (1),(2),(5),(null)) o(a)
select a,(select sum(x) from (select x from (values (1),(5)) t(x) where x>o.a union all select o.a) q) from (values (1),(2),(5),(null)) o(a)
select a,(select sum(x) from (select x from (values (1),(5)) t(x) except select o.a) q) from (values (1),(2),(5),(null)) o(a)
select a, exists(select count(*) from (values (1)) t(x) where x=o.a), exists(select count(*) from (values (1)) t(x) where x=o.a having count(*)>0) from (values (1),(2),(null)) o(a)
select a, a in (select count(*) from (values (1),(2)) t(x) where x>=o.a), a not in (select x from (values (1),(3)) t(x) where x<=o.a) from (values (1),(2),(0),(null)) o(a)
select a,(select sum(x) from (values (1,2),(2,5)) t(k,x) left join (values (1),(2)) s(j) on s.j=t.k and s.j=o.a where s.j is null) from (values (1),(2),(5),(null)) o(a)
select a,(select count(*) from (select k from (values (1),(2),(2)) t(k) where k>=o.a group by k) q) from (values (1),(2),(5),(null)) o(a)
select a,(select count(*) from (values (1),(2),(3)) t(k) full join (select j from (values (2),(3),(9)) s(j) where j>o.a) s on t.k=s.j) from (values (1),(2),(5),(null)) o(a)
select a%2 k, sum(a), (select max(x) from unnest([1,2,3]) u(x) where x>a%2) from (values (1),(2),(5),(null)) o(a) group by a%2
select a%2 k, (select sum(x) from unnest([a%2,10]) u(x)) from (values (1),(2),(5)) o(a) group by a%2
select a, (select sum(x) from unnest(list_value(max(a),10)) u(x)) from (values (1),(2),(5)) o(a) group by a
select * from (values (1,[1,2]),(2,[5])) o(a,l) left join unnest(o.l) u(x) on x>a
select * from (values (1,[1,2]),(2,[5]),(3,null)) o(a,l) left join unnest(o.l) u(x) on x>a where exists (select 1 from unnest(o.l) z(q) where q=a)
select a from (values (1,[1,2]),(2,[5]),(3,null)) o(a,l) where a in (select x from unnest(l) u(x))
select a from (values (1,[1,2]),(2,[5]),(3,null)) o(a,l) where a not in (select x from unnest(l) u(x))
select a from (values (1,[1,2]),(2,[5]),(3,null)) o(a,l) where 2 in (select (select max(x) from unnest(l) u(x) where x>=i.k) from (values (1),(2)) i(k))
select (select (select (select sum(x)+c.v from unnest(a.l) u(x)) from (values (1),(2)) c(v) where c.v=b.v) from (values (1)) b(v)) from (values ([1,2]),([3]),(null)) a(l)
select a,(select sum((select max(b.k) from (values (1),(2)) c(m) where c.m=a.a)) from (values (1),(2),(3)) b(k) where b.k<=a.a) from (values (1),(2),(4)) a(a)
select a,(select x from (values (1),(1)) t(x) where x=o.a) from (values (2)) o(a)
select a,(select any_value(k) from (values (1),(2)) t(k) where k = (select max(x) from unnest(o.l) u(x))) from (values (1,[1,2]),(2,[1]),(3,[7])) o(a,l)
with recursive t(n,l) as (select 1,[1,2] union all select n+1,l||[n] from t where n<4 and (select count(*) from unnest(l) u(x) where x<=n)>0) select n,l from t
with c as (select a,(select sum(x) from unnest(l) u(x)) s from (values (1,[1,2]),(2,[5])) o(a,l)) select * from c x join c y on x.a=y.a
select a,(with q as (select 5 z) select max(z+o.a) from q) from (values (1),(2)) o(a)
select a,(select sum(k) from (values (1,1),(1,2),(2,3)) t(k,v) group by rollup(k) having sum(k)=o.a) from (values (4),(2),(9)) o(a)
select a,(select list_extract(x,1) from (select o.l as x) q) from (values (1,[7])) o(a,l)
select a, (select s from (select sum(x) s, x%2 m from unnest(o.l) u(x) group by m) where m=o.a) from (values (1,[1,2,3]),(0,[1,2]),(0,[1])) o(a,l)
select list_transform([1,2,3], lambda x: x + 1)
select list_transform([1,null,3], lambda x, i: x * 10 + i), list_transform([], lambda x: x + 1)
select list_filter([1,2,3,null], lambda x: x > 1), list_filter([5,6,7], lambda x, i: i <> 2)
select list_reduce([1,2,3], lambda a, x: a + x), list_reduce([1,2,3], lambda a, x, i: a + x * i), list_reduce([1,2,3], lambda a, x, i: a + x * i, 100)
select list_reduce([]::int[], lambda a, x: a + x, 5), list_reduce([1], lambda a, x: a + x)
select list_reduce([]::int[], lambda a, x: a + x)
select list_reduce(['a','b','c'], lambda a, x: a || x), list_reduce(['a','b'], lambda a, x: a || x, 'z')
select list_reduce([1.5,2.5], lambda a, x: a + x), list_reduce([1,2], lambda a, x: a + x * 0.5)
select list_reduce([1,2], lambda a, x: a || 'q')
select [x * 2 for x in [1,2,3] if x > 1], [x for x in null], [i for x, i in ['a','b']]
select k, list_transform(l, lambda x: x + k) from (values (1,[1,2]),(2,null),(3,[]),(4,[7])) t(k,l) order by k
select list_transform([[1,2],[3]], lambda x: list_transform(x, lambda y: y + len(x)))
select list_transform([1,2], lambda x: list_transform([10,20], lambda y: x + y))
select list_transform([1,2], lambda x: list_transform([10,20], lambda x: x + 1))
select list_transform([{'a': 1, 'b': 'x'}], lambda s: s.a + 1), list_transform([{'a': 1}], lambda s: {'q': s.a, 'z': s})
select list_transform(['a','bb'], lambda s: length(s)), list_transform(['a','bb'], lambda s: upper(s) || '!')
select g, list_transform(list(x order by x), lambda y: y + sum(x)) from (values (1,1),(1,2),(2,5)) t(g,x) group by g order by g
select g, list_filter([1,2,3], lambda y: y > g) from (values (1),(1),(2)) t(g) group by g order by g
select x, list_transform([1,2], lambda y: y + sum(x) over ()) from (values (1),(2)) t(x) order by x
select list_transform([1,2], lambda y: (select 1))
select list_transform([1,2], lambda y: sum(y))
select list_filter([1,2], lambda y: 'a')
select list_transform([1,2], lambda x: cast('a' as int))
select list_transform([]::int[], lambda x: cast('a' as int))
select case when false then list_transform([1,2], lambda x: 1 // 0) else [1] end
select list_transform([1,0], lambda x: 1 // x)
select list_transform([1,2], lambda x: null), list_filter([1,2], lambda x: null), list_filter([null], lambda x: true)
select list_transform([1.5,2.25], lambda x: x * 2), list_transform([1.5::double], lambda x: x / 0)
select list_transform([date '2024-01-01'], lambda d: d + 1), list_transform([timestamp '2024-01-01'], lambda d: year(d))
select list_transform([1::decimal(38,0)], lambda x: x + 1), list_transform([9223372036854775807::decimal(38,0)], lambda x: x * 10)
select x from (values (1,[1,2]),(2,[3])) t(x,l) where len(list_filter(l, lambda y: y > x)) > 0
select sum(list_reduce(l, lambda a, y: a + y)) from (values (1,[1,2]),(2,[3])) t(x,l)
select list_transform(l, lambda x: x), count(*) from (values ([1,2]),([1,2]),([3])) t(l) group by all order by 2, 1
select unnest(list_transform([1,2], lambda x: x + 1))
select (select list(x + k) from unnest(list_transform(l, lambda y: y * k)) u(x)) from (values (1,[1,2]),(2,[3])) t(k,l)
select list_reduce([[1],[2,3]], lambda a, x: a || x)
select list_reduce([1,2,3], lambda a, x: a + x, null), list_reduce(null, lambda a, x: a + x), list_reduce([1,null,3], lambda a, x: a + x)
select list_reduce([1,null,3], lambda a, x: coalesce(a,0) + coalesce(x,0))
select list_transform(5, lambda x: x)
select list_reduce([1,2], lambda x: x)
select list_filter([1,2], lambda a, b, c: true)
select list_transform([1,2], 3)
select list_transform([null], lambda x: x), list_transform([null], lambda x: x + 1)
select list_apply([true,false], lambda x: not x), array_transform([1], lambda x: x::text), array_filter([1], lambda x: x = 1), array_reduce([1,2], lambda a, b: a * b), filter([1], lambda x: true), apply([1], lambda x: 2), reduce([1,3], lambda a, b: greatest(a, b))
select a.x, b.l from (values (1),(2)) a(x) join (values ([1,2]),([2,3])) b(l) on list_contains(list_transform(b.l, lambda y: y + a.x), 5) order by 1
select list_reduce(['1'::blob], lambda a, x: a), list_transform([1], lambda x: [x, x]), list_transform([1], lambda x: map {x: 1})
select list_transform([1,2,3], lambda x: x in (1,3)), list_transform(['ab','b'], lambda x: x like 'a%'), list_transform(['ab'], lambda x: x[1:1])
select list_reduce([1,2], lambda a, x: coalesce(a, 0) + x, null), list_reduce([]::int[], lambda a, x: a, null), list_reduce(l, lambda a, x: coalesce(a, x), n) from (values ([1], null::int), (null, 3), ([], 4)) t(l, n)
select list(x) from (values (3),(1),(null),(2)) t(x)
select g, list(x order by x desc) from (values (1,3),(1,1),(2,null),(2,2)) t(g,x) group by g order by g
select g, list(distinct x) from (values (1,3),(1,1),(1,3),(2,null),(2,2),(2,null)) t(g,x) group by g order by g
select string_agg(x, '-' order by x desc) from (values ('a'),('b'),(null)) t(x)
select string_agg(x) from (values (1),(2),(null)) t(x)
select string_agg(distinct x, ',' order by x) from (values ('b'),('a'),('b')) t(x)
select list(x) from (values (3)) t(x) where x > 5
select list(x) filter (x > 1) from (values (3),(1),(2)) t(x)
select min(x, 2), max(x, 2) from (values (3),(1),(2),(null)) t(x)
select arg_min(x, y), arg_max(x, y), arg_max(x, y, 2) from (values ('a',3),('b',1),('c',null),(null,9),('d',2)) t(x,y)
select first(x order by y), last(x order by y), any_value(x order by y desc) from (values ('a',3),('b',1),(null,9)) t(x,y)
select last(x), first(x) from (values ('a',3),('b',1)) t(x,y)
select last(x) filter (y > 1) from (values ('a',3),('b',1)) t(x,y)
select list(x) from (select x from (values (3),(1),(2)) t(x) order by x)
select list(x), count(*) from (select x from (values (3),(1),(2)) t(x) order by x desc limit 2)
select g, h, list(x order by x), string_agg(x::text, '|' order by x), count(*) from (values (1,1,5),(1,2,4),(2,1,3),(2,1,2)) t(g,h,x) group by rollup(g,h) order by g, h
select x, list(x) over (order by x) from (values (3),(1),(2)) t(x) order by x
select x, list(x) over (order by x rows between 1 preceding and 1 following) from (values (3),(1),(2)) t(x) order by x
select g, x, list(x order by x desc) over (partition by g) from (values (1,3),(1,1),(2,2)) t(g,x) order by g, x
select g, x, string_agg(x::text, '+' order by x desc) over (partition by g order by x) from (values (1,3),(1,1),(2,2)) t(g,x) order by g, x
select x, list(distinct y) over (order by x) from (values (1,3),(2,1),(3,3),(4,null)) t(x,y) order by x
select x, sum(y) filter (y > 1) over (order by x), count(*) filter (y > 1) over (order by x) from (values (1,3),(2,1),(3,3),(4,null)) t(x,y) order by x
select sum(x order by x) from (values (1),(2)) t(x)
select list([x, x+1]) from (values (1),(2)) t(x)
select list({'a': x, 'b': x::text}) from (values (1),(2)) t(x)
select list(list(x)) from (values (1)) t(x)
select len(list(x)), list(x)[1], list_contains(list(x), 2) from (values (1),(2)) t(x)
select (select list(u*2) from unnest(l) t(u)) from (values ([1,2,3]),([]),(null)) t(l)
select list(d) from (values (1.25::decimal(38,2)),(null)) t(d)
select list(d) from (values (date '2024-01-01'),(timestamp '2024-01-02 03:04:05')) t(d)
select list(null)
select list(x order by y, x desc) from (values (1,1),(2,1),(3,0)) t(x,y)
select list(distinct x order by y) from (values (1,1),(2,1)) t(x,y)
select list(distinct x order by -x) from (values (1),(2),(1)) t(x)
select g from (values (1,3),(1,1),(2,2)) t(g,x) group by g having len(list(x)) > 1
select g from (values (1,3),(1,1),(2,2)) t(g,x) group by g order by list(x order by x) desc
select string_agg(x, null) from (values ('a'),('b')) t(x)
select string_agg(x, '') from (values ('a'),('b')) t(x)
select array_agg(x), group_concat(x, ';'), listagg(x, '/') from (values ('a'),('b')) t(x)
select unnest(list(x order by x)) from (values (2),(1)) t(x)
select max(x, 0) from (values (1)) t(x)
select max(x, null) from (values (1)) t(x)
select arg_max(x, y order by x) from (values (1,1),(2,1)) t(x,y)
select list(x) from (values (1.5::double),('nan'::double),(0.0)) t(x)
select list(x order by x nulls first) from (values (1),(null),(0)) t(x)
select count(distinct x), list(distinct x order by x), sum(x) from (values (1),(1),(2)) t(x)
select g % 2, list(g order by g) from range(6) t(g) group by g % 2 order by 1
select list(x order by x)[2:] from range(5) t(x)
select list(b) from (values ('ab'::blob),(null)) t(b)
select list(b order by b) from (values (true),(false),(null)) t(b)
select row_number() over (order by x), rank() over (order by list(x)) from (values (1),(2)) t(x) group by x order by 1
with t as (select x from (values (3),(1),(2)) v(x) order by x) select list(x), string_agg(x) from t
with t as (select x from (values (3),(1),(2)) v(x) order by x desc) select list(x) from t where x < 3
with t as (select x from (values (3),(1),(2)) v(x) order by x desc limit 2) select (select list(x) from t), (select sum(x) from t), (select list(x order by x) from t)
with recursive t(n) as (select 1 union all select n+1 from t where n < 5 order by n desc) select list(n) from t
select unnest(list(distinct x order by x)), count(*) from (values (2),(1),(2)) t(x)
select unnest(unnest([[1]]))
select list(unnest([1,2]))
select g, unnest(list(x order by x)) from (values (1,3),(1,1),(2,2)) t(g,x) group by g order by 1, 2
select g, list(x order by x desc nulls last), string_agg(s, '-' order by s), list(distinct x order by x) from (values (1, 3, 'c'), (1, 1, 'a'), (2, null, null), (2, 2, 'b'), (1, 3, 'c')) t(g, x, s) group by g order by g
select list(x), string_agg(s), max(x, 2), arg_max(s, x), first(s order by x) from (values (1, 3, 'c'), (1, 1, 'a')) t(g, x, s) where g > 5
select min(x, 2), arg_min(s, x), arg_max(x, x, 3), last(s order by x nulls first), list(x order by x) filter (g = 1) from (values (1, 3, 'c'), (1, 1, 'a'), (2, null, null), (2, 2, 'b'), (1, 3, 'c')) t(g, x, s)
select g, x, list(x order by x), grouping(g) + grouping(x) from (values (1, 3), (1, 1), (2, 2)) t(g, x) group by rollup(g, x) order by g, x
select g, x, list(x order by x), grouping(x) from (values (1, 3), (1, 1), (2, 2)) t(g, x) group by rollup(g, x) order by g, x
select unnest(list({'a': x} order by x desc)) from (values (1), (2)) t(x)
select list(x), first(x), last(x) from (select x from (values (2), (3), (1)) t(x) order by x) q
with q as (select x from (values (2), (3), (1)) t(x) order by x desc) select (select list(x) from q), (select string_agg(x, '') from q), (select sum(x) from q)
select (select list(u * 2) from unnest(l) t(u)) from (values ([3, 1]), ([]), (null)) t(l)
select x from (values (1, 3, 'c'), (1, 1, 'a')) t(g, x, s) where list(x) is null
select string_agg(s, s) from (values (1, 3, 'c'), (1, 1, 'a')) t(g, x, s)
select list(distinct x order by s) from (values (1, 3, 'c'), (1, 1, 'a')) t(g, x, s)
select list_unique([1,1,null,2]), list_sort(list_distinct([3,1,null,3,2,1]))
select list_sort([3,null,1]), list_sort([3,null,1],'DESC'), list_sort([3,null,1],'ASC','NULLS LAST'), list_reverse_sort([3,null,1]), list_reverse_sort([3,null,1],'NULLS LAST'), list_grade_up([3,null,1])
select list_sort([3,null,1],'DESC','NULLS FIRST'), list_reverse_sort([3,null,1],'NULLS FIRST')
select list_has_any([1,2],[2,3]), list_has_any([1,null],[null]), list_has_all([1,2],[2]), list_has_all([1,2],[]), list_has_all([1],[null]), list_has_any(null,[1])
select list_intersect([1,2,2,3,null],[3,2,null]), list_position([1,2,2],2), list_position([1],5), list_position([1,null],null), list_indexof([1,2],2)
select list_select([10,20,30],[3,1,7]), list_select([10,20],[-1]), list_select([10,20],[0]), list_select(null,[1])
select list_where([10,20,30],[true,false,true]), list_where([10,20,30],[true]), list_where([10],[true,true,false])
select list_resize([1,2],4), list_resize([1,2],1), list_resize([1,2],4,9), list_resize([1],null), list_resize(null,2)
select list_first([1,2]), list_last([1,2]), array_pop_back([1,2]), array_pop_front([1,2]), array_pop_back([]), list_any_value([null,3])
select list_sum([1,null,2]), list_sum([]), list_avg([1,2]), list_min([2,1,null]), list_max(['a','b']), list_count([1,null]), list_count([]), list_count(null), list_product([2,3])
select list_string_agg(['a',null,'b']), list_aggregate(['a','b'],'string_agg','-'), array_to_string(['a',null,'b'],'-'), array_to_string([1,2],', '), list_aggregate([1,2],'sum')
select list_bool_and([true,false]), list_bool_or([null,true]), list_stddev_samp([1,2,3]), list_var_pop([1,2]), list_bool_and([null]), list_var_samp([1]), list_stddev_pop([1,1])
select list_sum([1.5,2.5]), list_avg([1.5,null]), list_sum([1.5::double]), array_length([1,2]), array_unique([1]), list_max([[1],[2]]), list_min([{'a':1}])
select repeat([1,2],2), repeat([1],0), repeat([1],-1), list_sort([[2],[1,5],[1]]), list_sort(['b','a',null],'DESC'), list_distinct([[1],[1],null])
select list_sort([1.5::double,'nan'::double,0.0,'-inf'::double]), list_grade_up([3,null,1,3],'DESC'), list_grade_up([3,null,1,3],'ASC','NULLS FIRST')
select list_intersect([3,3],[2,3]), list_intersect([1],null), list_intersect(null,[1]), list_var_samp([1,2,4]), list_stddev_samp([]), list_var_pop([]), list_product([])
select list_transform([[3,1],[2]], lambda x: list_sort(x)), list_filter([[3,1],[2]], lambda l: list_sum(l) > 2), l, list_max(l) from (values ([1,2])) t(l)
select list_aggregate([1,2],'nope')
select list_sort([1],'x')
select list_sum(['a'])
select list_sort(5)
select array_to_string([1,null,2],null)
select list_contains([]::int[],null), list_contains([1],null), list_contains(l,x) from (values ([1::bigint],null),([],null),(null,null),([null],null),([1],1)) t(l,x)
select list_contains(map_keys(map {'a':1}),'a'), list_contains([1,2],2), list_distance([1,2],[1,3])
select len(list_distinct([1::int::variant, 1::bigint::variant, 'a'::variant])), list_has_any([1::int::variant],[1::bigint::variant]), list_has_all([1::int::variant],[2::bigint::variant])
select list_sort([3::variant,1::bigint::variant,2::int::variant])::varchar, list_max([1::variant,5::variant])::varchar
select list_contains([1::variant, 2::variant], 2::bigint::variant), len([1::variant, null])
!select list(g order by i), list_transform(list(g order by i), lambda x: x), [g for g in list(g)], [max(g)], {'a': max(g)} from (select i, st_geomfromtext(t) g from (values (1,'POINT (1 2)'),(2,'POINT (3 4)')) v(i,t))
!select list('POINT (1 2)'::geometry), ['POINT (1 2)'::geometry]
