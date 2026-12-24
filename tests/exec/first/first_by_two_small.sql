select count(*), sum(p), sum(s) from (select l_orderkey, first(l_partkey order by l_shipdate, l_linenumber) p, first(l_suppkey order by l_shipdate, l_linenumber) s from lineitem group by l_orderkey)
