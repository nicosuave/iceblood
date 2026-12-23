select l_suppkey, first(l_partkey order by l_shipdate, l_orderkey) from lineitem group by l_suppkey
