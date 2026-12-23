select count(*), sum(id) from lineitem where not (code = 0 or code is null or st = 'OPEN')
