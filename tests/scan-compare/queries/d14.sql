select * from (select o_orderkey k, o_clerk, case when o_orderkey%3=0 then null else o_totalprice end n from orders) order by n desc nulls last, k limit 5 offset 2
