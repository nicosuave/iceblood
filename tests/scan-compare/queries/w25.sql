select count(*), sum(id), count(st) from lineitem where st is not distinct from 'DONE'
