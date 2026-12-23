select count(*) from orders o join lineitem l on l_orderkey=o_orderkey where l_shipdate > o_orderdate + interval 100 day and o_orderkey < 2000;
