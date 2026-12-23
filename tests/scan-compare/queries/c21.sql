select * from (select l_returnflag f, l_linenumber n, count(*) c from lineitem where l_shipdate<date '1992-06-01' group by rollup(1,2)) where f='A' or n=2 or f is null order by f,n,c
