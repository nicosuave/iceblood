select o.k, l.l_partkey from lineitem l right join (select o_orderkey k from orders where o_orderdate = date '1995-03-15' and o_custkey < 20000) o on l.l_orderkey = o.k order by 1,2
