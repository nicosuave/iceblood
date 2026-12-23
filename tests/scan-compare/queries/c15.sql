select count(*) from lineitem where l_shipmode in ('AIRX','NOPE','RAIL') and l_shipdate < date '1992-04-01'
