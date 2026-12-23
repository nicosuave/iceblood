select count(*), sum(id), count(st) from lineitem where st is null or st like 'L%'
