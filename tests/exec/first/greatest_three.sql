select l_suppkey, max(l_extendedprice, 3) from lineitem group by l_suppkey
