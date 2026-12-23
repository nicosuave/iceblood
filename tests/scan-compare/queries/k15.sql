select count(*), sum(id) from lineitem where st <> 'DONE' or code = 0
