select count(*) from lineitem where l_orderkey not in (select k from (select o_orderkey k from orders where o_orderdate = date '1995-03-15' and o_custkey < 20000) o)
