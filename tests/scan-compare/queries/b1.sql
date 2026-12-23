select count(*), count(l_orderkey) from (select * from orders where o_orderkey < 2000) o left join lineitem l on l_orderkey=o_orderkey and l_shipdate > o_orderdate + interval '100' day;
