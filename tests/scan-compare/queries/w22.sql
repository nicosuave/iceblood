select count(*), sum(id), count(st) from lineitem where not (st > 'DONE')
