select count(*), sum(id) from lineitem where st not in ('DONE', 'OPEN')
