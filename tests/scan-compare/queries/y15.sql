select c_custkey, count(o_orderkey), sum(o_totalprice) from customer left join orders on c_custkey = o_custkey and c_acctbal > 0 group by c_custkey order by 1 limit 200
