select st, count(*) from lineitem where st <> 'DONE' and code not in (4) group by 1 order by 1
