select c_custkey, count(o_orderkey) filter (where o_totalprice > 100000), count(o_orderkey) from customer left join orders on c_custkey = o_custkey group by c_custkey order by 1 limit 100
