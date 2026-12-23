select o.k, (select sum(l_quantity) from lineitem l where l.l_orderkey = o.k) q from (select o_orderkey k from orders where o_orderdate = date '1995-03-15' and o_custkey < 20000) o order by 1
