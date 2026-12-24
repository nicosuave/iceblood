select count(*), max(c) from (select l_orderkey, arg_max(l_comment, l_extendedprice) c from lineitem group by l_orderkey)
