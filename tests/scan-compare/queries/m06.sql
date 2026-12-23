select count(*), sum(id) from lineitem where q not in (0, 1.00, 2.0, 4)
