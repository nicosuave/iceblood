select count(*), sum(id) from lineitem where not (code < 3 and id < 200000)
