select count(*), sum(id) from lineitem where code not in (0, 1, 2)
