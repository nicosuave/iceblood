select count(*), sum(id) from lineitem where not (code = 1 or id in (select id + 1 from lineitem where code = 4))
