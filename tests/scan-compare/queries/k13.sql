select count(*), sum(id) from lineitem where not (code = 0 or st = 'OPEN')
