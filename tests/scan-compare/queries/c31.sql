select sum(l_orderkey), sum(l_extendedprice) from lineitem where l_shipinstruct like '%BACK%' and l_shipmode like '%ZZ%'
