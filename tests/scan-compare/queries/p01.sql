select count(*), sum(id) from lineitem where st like 'DO%' and st <> 'DONE'
