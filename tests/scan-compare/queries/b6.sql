select count(*) from orders where o_orderdate - interval 3 day >= date '1998-07-28';
