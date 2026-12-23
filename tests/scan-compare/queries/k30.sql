select count(*), sum(id) from lineitem where not (code = 1 or code in (select code from lineitem where id < 60000 or id = 49999))
