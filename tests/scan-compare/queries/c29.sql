select sum(l_orderkey), sum(l_extendedprice) from lineitem where length(l_shipmode) > 20
