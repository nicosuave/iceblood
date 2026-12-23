select o_custkey, count(o_orderkey), count(*) from customer left join orders on c_custkey = o_custkey group by o_custkey order by 1 nulls first limit 50
