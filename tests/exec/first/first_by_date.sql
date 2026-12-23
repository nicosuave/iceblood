select l_suppkey, first(l_partkey order by l_shipdate) from lineitem group by l_suppkey
