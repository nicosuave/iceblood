select c_custkey, count(o_orderkey), count(*), sum(o_totalprice), min(o_orderdate), max(o_comment) from customer left join orders on c_custkey = o_custkey group by c_custkey order by 1 limit 200
