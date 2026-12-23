select count(*), sum(id), count(st) from lineitem where st not between 'A' and 'E'
