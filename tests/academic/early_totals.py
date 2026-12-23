"""Write pairs of queries: NAMEa.sql as it is, NAMEb.sql with totals made by join key before the join.

    python early_totals.py TPCDS_QUERIES TARGET

TPCDS_QUERIES holds q04.sql, q11.sql, q22.sql, q67.sql and q74.sql as DuckDB's tpcds extension has them.
Compare the pairs with compare.py, once over TARGET/*a.sql and once over TARGET/*b.sql.
"""
import os
import re
import sys

source, target = sys.argv[1:]
os.makedirs(target, exist_ok=True)


def pair(name, plain, early):
    for end, text in (("a", plain), ("b", early)):
        with open(f"{target}/{name}{end}.sql", "w") as f:
            f.write(text)


def read(n):
    with open(f"{source}/q{n}.sql") as f:
        return f.read()


q = read("67")
start, stop = q.index("(SELECT i_category", q.index("(SELECT") + 1), q.index(")dw1")
pair("q67", q, q[:start] + """(SELECT i_category, i_class, i_brand, i_product_name, d_year, d_qoy, d_moy, s_store_id, sum(s0) sumsales
 FROM (SELECT ss_item_sk, ss_store_sk, d_year, d_qoy, d_moy, sum(coalesce(ss_sales_price*ss_quantity,0)) s0
       FROM store_sales, date_dim WHERE ss_sold_date_sk=d_date_sk AND d_month_seq BETWEEN 1200 AND 1200+11
       GROUP BY ss_item_sk, ss_store_sk, d_year, d_qoy, d_moy) p, store, item
 WHERE ss_item_sk=i_item_sk AND ss_store_sk = s_store_sk
 GROUP BY rollup(i_category, i_class, i_brand, i_product_name, d_year, d_qoy, d_moy, s_store_id)""" + q[stop:])

keys = "i_product_name, i_brand, i_class, i_category"
pair("q22", read("22"), f"""SELECT {keys}, sum(s)::double/sum(c) qoh
FROM (SELECT inv_item_sk, sum(inv_quantity_on_hand) s, count(inv_quantity_on_hand) c FROM inventory, date_dim
      WHERE inv_date_sk=d_date_sk AND d_month_seq BETWEEN 1200 AND 1200 + 11 GROUP BY 1) p, item
WHERE inv_item_sk=i_item_sk GROUP BY rollup({keys})
ORDER BY qoh NULLS FIRST, {", ".join(k + " NULLS FIRST" for k in keys.split(", "))} LIMIT 100;""")

branch = re.compile(
    r"sum\((.+?)\) year_total\s*,\s*('\w') sale_type\s+FROM customer\s*,\s*(\w+)\s*,\s*date_dim\s+"
    r"WHERE c_customer_sk = (\w+)\s+AND (\w+) = d_date_sk(\s+AND d_year IN \([^)]*\))?", re.S)
for n in ("04", "11", "74"):
    q = read(n)
    early, count = branch.subn(
        lambda m: f"sum(yt0) year_total, {m[2]} sale_type FROM customer, (SELECT {m[4]} k0, d_year, sum({m[1]}) yt0 "
                  f"FROM {m[3]}, date_dim WHERE {m[5]} = d_date_sk{m[6] or ''} GROUP BY 1,2) p0 WHERE c_customer_sk = k0", q)
    assert count >= 2, f"q{n}: {count} branches found"
    pair(f"q{n}", q, early)

pair("inventory_item",
     "select i_item_id, sum(inv_quantity_on_hand) s from inventory, item where inv_item_sk=i_item_sk group by 1 order by s, 1 limit 10",
     "select i_item_id, sum(s0) s from (select inv_item_sk, sum(inv_quantity_on_hand) s0 from inventory group by 1), item "
     "where inv_item_sk=i_item_sk group by 1 order by s, 1 limit 10")
pair("inventory_warehouse_item",
     "select w_warehouse_name, i_item_id, sum(inv_quantity_on_hand) s from inventory, item, warehouse "
     "where inv_item_sk=i_item_sk and inv_warehouse_sk=w_warehouse_sk group by 1, 2 order by s, 1, 2 limit 10",
     "select w_warehouse_name, i_item_id, sum(s0) s from (select inv_warehouse_sk, inv_item_sk, sum(inv_quantity_on_hand) s0 "
     "from inventory group by 1, 2), item, warehouse where inv_item_sk=i_item_sk and inv_warehouse_sk=w_warehouse_sk "
     "group by 1, 2 order by s, 1, 2 limit 10")
pair("customer_state",
     "select ca_state, sum(ss_net_paid) s from store_sales, customer, customer_address "
     "where ss_customer_sk=c_customer_sk and c_current_addr_sk=ca_address_sk group by 1 order by 1",
     "select ca_state, sum(s0) s from (select ss_customer_sk, sum(ss_net_paid) s0 from store_sales group by 1), customer, "
     "customer_address where ss_customer_sk=c_customer_sk and c_current_addr_sk=ca_address_sk group by 1 order by 1")
