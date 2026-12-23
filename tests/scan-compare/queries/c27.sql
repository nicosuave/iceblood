select count(distinct l_suppkey), count(*) from lineitem where l_shipmode <> 'AIR' and l_shipdate<date '1992-03-01'
