select count(*), sum(id) from lineitem where s.t not like 'x1%'
