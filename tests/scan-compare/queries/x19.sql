select count(*), sum(id) from lineitem where s.t is null or s.t like 'DO%'
