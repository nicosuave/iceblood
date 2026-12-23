select c_custkey, count(distinct o_orderstatus), count(o_orderkey) from customer left join orders on c_custkey = o_custkey group by c_custkey order by 1 limit 100
