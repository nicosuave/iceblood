select count(*), sum(id) from lineitem where st > 'DONE' and st not in ('OPEN', 'x')
