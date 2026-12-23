select o_orderdate + interval 36 hour, o_orderdate - interval 1 day, o_orderdate + interval '1' year from orders where o_orderkey < 10 order by o_orderkey;
