select * from (select o_orderkey k, o_clerk, nullif(o_shippriority,0) n, o_comment from orders) order by n nulls first, k limit 5
