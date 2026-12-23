select c_custkey, sum(1), count(1), min(7), max(o_orderkey) from customer left join orders on c_custkey = o_custkey group by c_custkey order by 1 limit 100
