select count(*) from (select o_orderkey k from orders where o_orderdate = date '1995-03-15' and o_custkey < 20000) o where o.k not in (select l_orderkey from lineitem where l_shipmode = 'AIR')
