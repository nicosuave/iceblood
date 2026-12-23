select count(*), max(n) from (select count(*) n from lineitem union all select count(*) from orders)
