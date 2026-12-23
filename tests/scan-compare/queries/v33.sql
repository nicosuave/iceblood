select sum(id), sum(r), sum(k2), count(*) from lineitem where st like 'a%' 
