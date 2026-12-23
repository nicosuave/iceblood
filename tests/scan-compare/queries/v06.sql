select id, st, r, k2 from lineitem where k2 is not null and st is not null order by r desc, id limit 40
