select count(*), sum(l_quantity) from lineitem where l_orderkey between 1000000 and 30000000
