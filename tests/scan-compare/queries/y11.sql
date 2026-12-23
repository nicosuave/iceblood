select c_custkey, c_name, sum(o_totalprice + c_acctbal), max(c_acctbal) from customer left join orders on c_custkey = o_custkey group by c_custkey, c_name order by 1 limit 100
