select k from (select l_orderkey k from lineitem where l_shipdate<date '1992-04-01' union all select o_orderkey from orders) order by k desc limit 5
