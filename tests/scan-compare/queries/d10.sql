select o_orderpriority, count(*) from (select * from orders order by o_totalprice desc, o_orderkey limit 500) group by 1 order by 1
