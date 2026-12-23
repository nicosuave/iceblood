select count(*), sum(id) from lineitem where reg not in ('us', 'eu')
