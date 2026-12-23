select l_orderkey, l_comment, 'x' k from lineitem order by l_shipdate desc, l_orderkey, l_linenumber limit 0
