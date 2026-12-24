select count(*), sum(q) from (select l_orderkey, l_linenumber, sum(l_quantity) q from lineitem group by 1, 2) t
