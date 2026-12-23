select inv_warehouse_sk, inv_item_sk, sum(inv_quantity_on_hand) s from inventory group by 1,2 order by s desc, 1, 2 limit 10
