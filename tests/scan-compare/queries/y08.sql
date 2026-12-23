select c_custkey, count(o_orderkey) n from customer left join orders on c_custkey = o_custkey group by c_custkey having count(o_orderkey) = 0 order by 1 limit 100
