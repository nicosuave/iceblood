"""Heavy queries against iceblood serve, or duckflight's HTTP listener with --duckflight:
heavy.py URL TOKENFILE OUT.json [--duckflight] [--explain] [--together N] [NAME ...]"""
import json, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
import pyarrow as pa

Q, A, U = "google.stackoverflow.posts_questions", "google.stackoverflow.posts_answers", "google.stackoverflow.users"
N, O = "google.public_data.nyc_taxicab", "google.geo_openstreetmap.planet_features"
QUERIES = {
    "so_join3_top_answerers": f"SELECT u.display_name, count(*) AS answers, sum(a.score) AS score FROM {A} a JOIN {Q} q ON a.parent_id = q.id JOIN {U} u ON a.owner_user_id = u.id WHERE q.tags LIKE '%python%' GROUP BY u.id, u.display_name ORDER BY score DESC LIMIT 5",
    "so_median_hours_to_accept_by_tag": f"SELECT tag, count(*) AS n, median(date_diff('minute', q.creation_date, a.creation_date)) / 60 AS hours FROM (SELECT id, accepted_answer_id, creation_date, unnest(string_split(tags, '|')) AS tag FROM {Q}) q JOIN {A} a ON a.id = q.accepted_answer_id GROUP BY tag HAVING count(*) > 50000 ORDER BY hours, tag LIMIT 5",
    "so_tag_pairs": f"WITH t AS (SELECT id, unnest(string_split(tags, '|')) AS tag FROM {Q}) SELECT x.tag AS tag1, y.tag AS tag2, count(*) AS n FROM t x JOIN t y ON x.id = y.id AND x.tag < y.tag GROUP BY 1, 2 ORDER BY n DESC LIMIT 5",
    "so_window_best_answers_per_user": f"SELECT count(*) AS n, sum(score) AS score FROM (SELECT score, row_number() OVER (PARTITION BY owner_user_id ORDER BY score DESC, id) AS r FROM {A} WHERE owner_user_id IS NOT NULL) WHERE r <= 3",
    "so_text_search_all_bodies": f"SELECT 'questions' AS part, count(*) AS n FROM {Q} WHERE body ILIKE '%segmentation fault%' UNION ALL SELECT 'answers', count(*) FROM {A} WHERE body ILIKE '%segmentation fault%'",
    "so_regex_link_domains": f"SELECT regexp_extract(body, 'href=\"https?://([^/\"]+)', 1) AS domain, count(*) AS n FROM {A} GROUP BY domain ORDER BY n DESC LIMIT 6",
    "so_distinct_bodies": f"SELECT count(DISTINCT md5(body)) AS n FROM {A}",
    "nyc_group_by_second_and_place": f"SELECT count(*) AS groups, max(n) AS largest FROM (SELECT pickup_datetime, pickup_location_id, count(*) AS n FROM {N} GROUP BY pickup_datetime, pickup_location_id)",
    "nyc_exact_median_by_place": f"SELECT pickup_location_id, count(*) AS n, median(fare_amount) AS fare, quantile_cont(tip_amount, 0.95) AS tip95 FROM {N} GROUP BY 1 ORDER BY n DESC LIMIT 5",
    "nyc_moving_average_by_place": f"SELECT max(avg7) AS busiest FROM (SELECT p, d, avg(n) OVER (PARTITION BY p ORDER BY d ROWS 6 PRECEDING) AS avg7 FROM (SELECT pickup_location_id AS p, date_trunc('day', pickup_datetime) AS d, count(*) AS n FROM {N} GROUP BY 1, 2))",
    # Something has to need the ranks: iceblood doesn't sort for the largest one, which is the number of rows.
    "nyc_sort_2014": f"SELECT count(*) AS n, sum(r % 7 * CAST(total_amount AS BIGINT)) AS mix, max(r) AS last FROM (SELECT total_amount, row_number() OVER (ORDER BY total_amount DESC, pickup_datetime, dropoff_datetime) AS r FROM {N} WHERE data_file_year = 2014)",
    "osm_distinct_ids": f"SELECT count(DISTINCT osm_id) AS ids, count(DISTINCT osm_way_id) AS ways FROM {O}",
    "osm_top_amenities": f"SELECT all_tags['amenity'] AS amenity, count(*) AS n FROM {O} WHERE all_tags['amenity'] IS NOT NULL GROUP BY 1 ORDER BY n DESC LIMIT 5",
    "osm_full_geometry_scan": f"SELECT feature_type, count(*) AS n, sum(length(geometry)) AS chars, max(length(geometry)) AS longest FROM {O} GROUP BY 1 ORDER BY chars DESC",
}


def run(url, token, sql, timeout=600):
    start = time.time()
    try:
        path, body = ("/streaming-query", json.dumps({"query": sql, "useCache": False})) if duckflight else ("/v1/query", sql)
        request = urllib.request.Request(url + path, data=body.encode(), headers={"Authorization": "Bearer " + token, "User-Agent": "curl/8", "Content-Type": "application/json" if duckflight else "text/plain"})
        rows = pa.ipc.open_stream(urllib.request.urlopen(request, timeout=timeout)).read_all().to_pylist()
        return {"seconds": round(time.time() - start, 2), "rows": rows[:6]}
    except urllib.error.HTTPError as error:
        return {"seconds": round(time.time() - start, 2), "error": f"{error.code} {error.read()[:600].decode(errors='replace')}"}
    except Exception as error:
        return {"seconds": round(time.time() - start, 2), "error": repr(error)[:600]}


args = sys.argv[1:]
explain, duckflight = "--explain" in args, "--duckflight" in args
together = 1
args = [arg for arg in args if arg not in ("--explain", "--duckflight")]
if "--together" in args:
    i = args.index("--together"); together = int(args[i + 1]); del args[i:i + 2]
url, token, out = args[0], open(args[1]).read().strip(), args[2]
names = args[3:] or list(QUERIES)
results = {}


def one(name):
    results[name] = r = run(url, token, ("EXPLAIN " if explain else "") + QUERIES[name])
    print(f"{r['seconds']:8.2f} s  {name}  {'ERROR ' + r['error'] if 'error' in r else ('ok' if explain else r['rows'])}", flush=True)
    json.dump(results, open(out, "w"), indent=1, default=str)


# The start of the container isn't part of the first query.
print(f"{run(url, token, 'SELECT 1')['seconds']:8.2f} s  start", flush=True)
start = time.time()
with ThreadPoolExecutor(together) as pool: list(pool.map(one, names))
print(f"all: {time.time() - start:.1f} s, {together} at once")
