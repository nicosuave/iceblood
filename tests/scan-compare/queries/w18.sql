select count(*), sum(id), count(st) from lineitem where not (st like 'DO%' or st like 'O%')
