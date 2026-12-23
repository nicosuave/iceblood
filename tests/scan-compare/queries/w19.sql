select count(*), sum(id), count(st) from lineitem where st is distinct from 'DONE' and code = 4
