select count(*) from (select ss_customer_sk, ss_item_sk, count(*) c from store_sales group by 1,2 having count(*)>4)
