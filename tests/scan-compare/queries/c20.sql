select * from (select l_returnflag f, sum(l_quantity) q, count(*) n from lineitem where l_shipdate<date '1992-06-01' group by 1) where (f='A' and q>10) or (f='R' and n>5) order by f
