select count(*), sum(id) from lineitem where code <> 1.0 and id not in (1, 5, 100000)
