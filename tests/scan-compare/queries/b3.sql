select count(*) from orders where o_orderdate + interval 100 day < date '1992-06-01';
