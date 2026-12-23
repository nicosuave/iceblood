select sum(id), sum(r), sum(k2), count(*) from lineitem where k2 is not null and st is not null 
