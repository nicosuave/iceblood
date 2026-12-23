select a.*, c_name from (select * from orders where o_orderstatus='F' order by o_orderdate desc, o_orderkey limit 20) a join customer on o_custkey=c_custkey order by o_orderkey
