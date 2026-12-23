select c_custkey, count(*) from customer left join orders on c_custkey = o_custkey and o_totalprice > 300000 group by c_custkey order by 2 desc, 1 limit 100
