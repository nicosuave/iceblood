select count(*), sum(id), count(st) from lineitem where id is null or st is null
