select c_custkey, count(coalesce(o_orderkey, 1)), sum(coalesce(o_totalprice, 5)) from customer left join orders on c_custkey = o_custkey group by c_custkey order by 1 limit 100
