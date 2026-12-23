select cast(l_extendedprice as decimal(38,2))*10000000000000 w, count(*) from lineitem where l_shipdate<date '1992-02-01' group by 1 order by 1 desc limit 5
