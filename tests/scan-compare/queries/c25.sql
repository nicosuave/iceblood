select count(*) from (select l_orderkey from lineitem where l_shipdate<date '1992-05-01' intersect select o_orderkey from orders where o_orderdate>date '1992-02-01')
