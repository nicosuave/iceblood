select count(*) from (select ss_item_sk, d_date, count(*) c from store_sales, date_dim where ss_sold_date_sk=d_date_sk group by 1,2 having count(*)>4)
