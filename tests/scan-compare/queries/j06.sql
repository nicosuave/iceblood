select count(*), sum(l_quantity) from lineitem l left join (select o_orderkey k from orders where o_orderdate = date '1995-03-15' and o_custkey < 20000) o on l.l_orderkey = o.k where o.k is not null
