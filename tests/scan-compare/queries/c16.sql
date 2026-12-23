select count(*), min(l_orderkey) from lineitem where l_shipinstruct = 'NONESUCH' or l_quantity=3 and l_shipdate < date '1992-03-01'
