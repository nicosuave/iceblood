select count(*), sum(id), count(st) from lineitem where st not in ('DONE','OPEN') or st is null
