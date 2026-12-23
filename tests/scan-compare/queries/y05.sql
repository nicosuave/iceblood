select c_nationkey, count(o_orderkey), sum(o_totalprice), count(*) from customer left join orders on c_custkey = o_custkey group by c_nationkey order by 1
