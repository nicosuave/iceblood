select l_orderkey, sum(l_quantity) from lineitem group by l_orderkey order by l_orderkey limit 10
