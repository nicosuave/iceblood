select count(*), sum(id) from lineitem where s.a is null and s is not null
