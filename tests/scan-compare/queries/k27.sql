select count(*), sum(id) from lineitem where not (st = 'DONE' and code in (0,1,2) and reg = 'eu')
