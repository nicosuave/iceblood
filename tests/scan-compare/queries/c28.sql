select sum(l_orderkey), sum(l_extendedprice) from lineitem where l_shipmode like '%ZZ%'
