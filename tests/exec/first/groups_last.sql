select l_partkey, count(*), sum(l_extendedprice) from lineitem group by l_partkey order by l_partkey desc limit 10
