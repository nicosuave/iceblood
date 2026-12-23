select k, count(*) from (select l_linenumber k from lineitem where l_shipdate<date '1992-04-01' union all select o_shippriority from orders where o_orderdate<date '1992-04-01') group by k order by k
