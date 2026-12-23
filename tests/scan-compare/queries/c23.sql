select count(*) from orders o full join (select l_orderkey k from lineitem where l_shipdate<date '1992-03-01') l on o_orderkey=k and o_orderdate<date '1992-02-01'
