select count(*) from lineitem where l_shipdate >= date '1995-01-01' and l_shipdate < date '1995-01-01'+interval 40 day
