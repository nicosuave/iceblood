select count(*), count(o_orderkey), sum(o_totalprice) from customer left join orders on c_custkey = o_custkey
