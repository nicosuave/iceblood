select count(*), sum(id), count(st) from lineitem where st is null and st like 'D%'
