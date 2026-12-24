select count(*), max(s) from (select l_orderkey, sum(l_quantity) s from lineitem group by l_orderkey)
