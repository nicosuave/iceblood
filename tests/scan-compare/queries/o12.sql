select st, count(*), sum(id) from lineitem where r < 20 group by 1 order by 1
