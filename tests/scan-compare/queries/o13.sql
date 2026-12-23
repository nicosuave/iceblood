select count(*), min(id), max(id) from lineitem where id in (7, 8, 14, 15, 500000, 500001, 500003)
