select count(*), max(q) from (select l_orderkey, l_suppkey, sum(l_quantity) q from lineitem group by 1, 2) t
