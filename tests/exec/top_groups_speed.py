"""top_groups_speed.py DATA BIN...: groupings with a top 10 by an aggregate, each build in turns.

DATA is the folder of survey.py. Prints the best of six runs in milliseconds, 4 workers, data cache off."""
import re
import subprocess
import sys

data, *bins = sys.argv[1:]
s = f"'{data}/sale.parquet'"
Q = {
    "mon_item": f"select date_trunc('month',day) m,item,sum(amount) from {s} group by all order by 3 desc limit 10",
    "shop_item": f"select shop,item,sum(amount) from {s} group by all order by 3 desc limit 10",
    "mon_item_n": f"select date_trunc('month',day) m,item,count(*) from {s} group by all order by 3 desc limit 10",
    "cust": f"select cust,sum(amount) from {s} group by all order by 2 desc limit 10",
    "cust_n": f"select cust,count(*) from {s} group by all order by 2 desc limit 10",
    "cust_shop": f"select cust,shop,count(*) from {s} group by all order by 3 desc limit 10",
    "text_two": f"select status,note,count(*) from {s} group by all order by 3 desc,1,2 limit 10",
    "note": f"select note,count(*) from {s} group by all order by 2 desc,1 limit 10",
    "skew": f"select (power(id%1000003/1000003.0,6)*4000000)::int k,item%2 j,count(*) n from {s} group by all order by 3 desc limit 10",
    "cust_day": f"select cust,day,sum(qty) from {s} group by all order by 3 desc limit 10",
    "item": f"select item,shop%7 z,sum(qty) from {s} group by all order by 3 desc limit 10",
    # Distinct values that only the first groups need.
    "distinct_skew": f"select case when id%3=0 then 7 else cust end k,sum(amount) x,count(distinct item) from {s} group by all order by x desc limit 5",
    "distinct_two": f"select cust,count(*),count(distinct item),count(distinct shop) from {s} group by all order by 2 desc,1 limit 10",
    "distinct_avg": f"select item,avg(price),count(distinct cust) from {s} group by all order by 2 desc limit 10",
}
print(' ' * 14, *[b[-6:] for b in bins])
for n, q in Q.items():
    best = {}
    for _ in range(2):
        for b in bins:
            o = subprocess.run([b, "--no-init", "--repeat", "3", "--workers", "4", "--cache-memory", "0", q], capture_output=True, text=True, check=True)
            t = [int(v) / 1e3 for v in re.findall(r"time_us=(\d+)", o.stdout + o.stderr)]
            best[b] = min(best.get(b, 1e9), *t)
    print(f'{n:14}', *[f'{best[b]:6.0f}' for b in bins], flush=True)
