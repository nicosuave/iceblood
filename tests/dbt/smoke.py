"""Builds a small project twice with the installed dbt-iceblood, in a folder: `python tests/dbt/smoke.py`. Needs nothing but that package."""

import pathlib
import subprocess
import sys
import tempfile

FILES = {
    "dbt_project.yml": "{name: smoke, version: 1.0.0, profile: smoke}",
    "profiles.yml": "smoke: {target: dev, outputs: {dev: {type: iceblood, folder: ./tables, schema: shop, threads: 2}}}",
    "seeds/orders.csv": "id,day,total\n1,2026-01-01,10.5\n2,2026-01-02,20\n",
    "models/days.sql": "{{ config(materialized='incremental', incremental_strategy='merge', unique_key='day', partitioned_by='month(day)') }}\n"
    "select day, sum(total) as total from {{ ref('orders') }} group by day",
    "models/best.sql": "{{ config(materialized='view') }} select max(total) as total from {{ ref('days') }}",
    "models/schema.yml": "models: [{name: days, columns: [{name: day, data_tests: [unique, not_null]}]}]",
}
RUN = "import sys; from dbt.cli.main import cli; sys.exit(cli())"

with tempfile.TemporaryDirectory() as d:
    for name, text in FILES.items():
        path = pathlib.Path(d, name)
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)

    def dbt(*args):
        done = subprocess.run([sys.executable, "-c", RUN, "--no-send-anonymous-usage-stats", *args], cwd=d, capture_output=True, text=True)
        if done.returncode != 0:
            sys.exit(done.stdout + done.stderr)
        return done.stdout

    dbt("build")
    dbt("build")
    out = dbt("show", "--inline", "select total, (select count(*) from {{ ref('days') }}) as days from {{ ref('best') }}", "--output", "json")
    assert '"total": 20.0' in out and '"days": 2' in out, out
print("ok")
