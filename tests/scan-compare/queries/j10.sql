select count(*) from orders o where o_orderdate = date '1995-03-15' and not exists (select 1 from lineitem l where l_orderkey = o_orderkey and l_quantity > 45)
