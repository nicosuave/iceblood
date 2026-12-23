select count(*), sum(id) from lineitem where not (st like 'DO%' or code = 4)
