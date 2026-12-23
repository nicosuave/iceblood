select upper(l_comment) c, l_orderkey o, l_partkey+1 from lineitem where l_partkey%7=3 order by o desc, l_linenumber limit 11
