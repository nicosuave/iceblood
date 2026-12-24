select count(*), max(c) from (select l_suppkey, arg_min(l_comment, l_shipdate) c from lineitem group by l_suppkey)
