select c.c_custkey, count(o_orderkey) from customer c left join orders o on o.o_custkey = c.c_custkey where c.c_custkey between 100 and 130 group by 1 order by 1
