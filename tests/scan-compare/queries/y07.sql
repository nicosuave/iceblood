select c_custkey, count(o_orderkey) from customer left join orders on c_custkey = o_custkey where o_orderkey is null group by c_custkey order by 1 limit 100
