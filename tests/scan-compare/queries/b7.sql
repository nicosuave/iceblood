select count(*) from orders join lineitem on l_orderkey=o_orderkey where l_receiptdate - interval 30 day > o_orderdate and o_orderdate >= date '1998-07-25' - interval '90' day;
