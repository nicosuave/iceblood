select sum(id), sum(r), sum(k2), count(*) from lineitem where id % 3 = 0 
