select count(*), sum(id), count(st) from lineitem where st is distinct from null
