#!/usr/bin/env python3
"""Runs joins whose fact table is read ahead on the side, many times, and fails if one doesn't finish or answers differ.

Usage: side_reads.py LAKE BINARY [RUNS]

LAKE is the s3:// folder of a TPC-DS lake (`bench make --suite tpcds`), served as in README.md: the wait needs a round
trip. SF1 is enough, SF10 hits it more often. A worker once took its connections for idle while columns that had
landed on the side weren't in the cache yet, and the units that wanted them waited forever.

The second query scans a dimension without a filter first. At SF10 the fact table's columns must come during that step
(pkg/engine/beside.blood), so it fails too if the fact table's own step still requests most of its bytes.

The third scans the days first, whose rows are there with the footers, and another dimension next. What is read ahead of the fact table,
whose files are ordered by day, must be of those days (pkg/engine/known_keys.blood): at SF10 it fails if that costs over a tenth more bytes
than reading nothing ahead.
"""
import os
import re
import subprocess
import sys

FILTERED = ("SELECT count(*) FROM inventory, date_dim WHERE inv_date_sk = d_date_sk "
            "AND d_date BETWEEN DATE '2000-05-25' AND DATE '2000-07-24'")
WHOLE = ("SELECT c_birth_country, c_last_name, c_email_address, c_login, c_customer_id, d_year, sum(ws_ext_list_price) p "
         "FROM customer, web_sales, date_dim WHERE c_customer_sk = ws_bill_customer_sk AND ws_sold_date_sk = d_date_sk "
         "AND d_year IN (2001, 2002) GROUP BY ALL ORDER BY p DESC, c_customer_id LIMIT 5")
DAYS = ("SELECT i_brand, sum(cs_sales_price) p FROM catalog_sales, item, date_dim WHERE cs_item_sk = i_item_sk AND cs_sold_date_sk = d_date_sk "
        "AND i_current_price BETWEEN 1 AND 1.5 AND d_date BETWEEN DATE '2000-02-10' AND DATE '2000-04-10' GROUP BY i_brand ORDER BY p DESC, i_brand LIMIT 5")
lake, binary = sys.argv[1:3]
runs = int(sys.argv[3]) if len(sys.argv) > 3 else 20
env = {k: v for k, v in os.environ.items() if k.upper() not in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")}


def run(query, *more):
    return subprocess.run([binary, "--no-init", "--folder", lake, *more, query], env=env, capture_output=True, text=True,
                          timeout=20, check=True).stdout


def megabytes(step):
    """What a step of EXPLAIN ANALYZE requested."""
    found = re.search(r"([\d.,]+) (bytes|KB|MB|GB) in", step)
    return float(found[1].replace(",", "")) * {"bytes": 1e-6, "KB": 1e-3, "MB": 1, "GB": 1e3}[found[2]] if found else 0.0


failed = False
for query in (FILTERED, WHOLE, DAYS):
    stuck, answers = 0, {run(query, "--without", "ahead")}
    for k in range(runs):
        try:
            answers.add(run(query, "--workers", str(2 + k % 3)))
        except subprocess.TimeoutExpired:
            stuck += 1
    print(f"{stuck} of {runs} runs didn't finish, {len(answers)} different answers")
    failed = failed or stuck > 0 or len(answers) != 1
steps = {m[1]: megabytes(m[0]) for m in re.finditer(r"^\d+\. scan (\w+):.*", run("EXPLAIN ANALYZE " + WHOLE), re.M)}
print(f"customer's step requested {steps['customer']:.1f} MB, web_sales' own {steps['web_sales']:.1f} MB")
if steps["customer"] >= 4: failed = failed or steps["web_sales"] > steps["customer"]
network = [re.search(r"^network: [\d,]+ requests, ([\d.,]+) MB", run("EXPLAIN ANALYZE " + DAYS, *more), re.M) for more in ([], ["--without", "ahead"])]
if all(network):
    ahead, plain = (float(m[1].replace(",", "")) for m in network)
    print(f"two months of sales took {ahead:.1f} MB, without reading ahead {plain:.1f} MB")
    if plain >= 10: failed = failed or ahead > plain * 1.1
sys.exit(1 if failed else 0)
