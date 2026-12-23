select id from lineitem where a in (select a from lineitem where id%50000=7) order by id
