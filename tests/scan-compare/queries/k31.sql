select count(*) filter (where not (code = 1 or st = 'DONE')), count(*) filter (where not (code = 1 and st = 'DONE')) from lineitem
