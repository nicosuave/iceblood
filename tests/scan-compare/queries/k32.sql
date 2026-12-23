select not (code = 1 or st = 'DONE') a, not (code = 1 and st = 'DONE') b, count(*) from lineitem group by 1, 2 order by 1, 2
