select * from (select id, s, v from lineitem where v < 3) where s is not null order by s, v, id limit 15
