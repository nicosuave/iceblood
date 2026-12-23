select count(*), sum(id) from lineitem where not (st >= 'DONE' and st < 'P') or st is null
