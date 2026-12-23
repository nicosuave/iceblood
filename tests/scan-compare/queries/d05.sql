select l_orderkey, l_linenumber, l_comment, l_extendedprice*(1-l_discount) r from lineitem order by l_extendedprice*(1-l_discount) desc, l_orderkey, l_linenumber limit 6
