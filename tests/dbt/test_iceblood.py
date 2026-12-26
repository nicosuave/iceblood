"""What dbt's own tests don't know about: Iceberg settings, changes between tables and views, and the profile."""

import json

import pytest
from dbt.adapters.base import impl as base_impl
from dbt.adapters.iceblood import impl
from dbt.adapters.iceblood.credentials import IcebloodCredentials
from dbt.adapters.iceblood.script import split
from dbt.tests.util import get_connection, run_dbt, write_file
from dbt_common.exceptions import DbtRuntimeError

ROWS = "select * from (values (1, 'a', timestamp '2026-01-05 10:00:00'), (2, 'b', timestamp '2026-02-05 10:00:00')) t(id, name, made)"


def rows(project, sql):
    return [tuple(r) for r in project.run_sql(sql.replace("$s", project.test_schema), fetch="all")]


def snapshots(project, table):
    return rows(project, f"select operation from $s.{table}.snapshots order by committed_at")


class TestConstraints:
    """Incremental models keep the constraints that their table was made with, whatever the strategy."""

    @pytest.fixture(scope="class")
    def models(self):
        new = "select {{ var('id', 1) }} as id, '{{ var('mail', 'a') }}' as mail, {{ var('age', 30) }} as age"
        names = {"added": "append", "merged": "merge", "swapped": "delete+insert"}
        config = "{{{{ config(materialized='incremental', incremental_strategy='{}', unique_key={}) }}}}"
        files = {f"{name}.sql": config.format(how, "none" if how == "append" else "'id'") + new for name, how in names.items()}
        files["schema.yml"] = "models:" + "".join(
            f"""
  - name: {name}
    config: {{contract: {{enforced: true}}, on_schema_change: append_new_columns}}
    constraints: [{{type: primary_key, columns: [id]}}, {{type: unique, name: one_mail, columns: [mail]}}]
    columns:
      - {{name: id, data_type: integer}}
      - {{name: mail, data_type: varchar}}
      - {{name: age, data_type: integer, constraints: [{{type: check, expression: age >= 18}}]}}
"""
            for name in names
        )
        return files

    def test_enforced(self, project):
        def run(passed, **new):
            results = run_dbt(["run", "--vars", json.dumps(new)], expect_pass=passed == 3)
            assert sum(r.status == "success" for r in results) == passed, [r.message for r in results]
            return [r.message for r in results]

        run(3)
        run(3, id=2, mail="b")
        assert all("one_mail" in m for m in run(0, id=3, mail="b"))
        assert all("age" in m for m in run(0, id=3, mail="c", age=17))
        # The row of id 2 changes, except where it is only added.
        assert len([m for m in run(2, id=2, mail="c") if "key" in m]) == 1
        for table, mail in (("added", "b"), ("merged", "c"), ("swapped", "c")):
            assert rows(project, f"select id, mail from $s.{table} order by id") == [(1, "a"), (2, mail)]

    def test_engine_without_keys(self, project, monkeypatch):
        monkeypatch.setattr(impl, "FIRST_WITH_KEYS", (10**6, 0))
        warnings = []
        monkeypatch.setattr(base_impl, "warn_or_error", lambda event: warnings.append(event.constraint))
        assert len(run_dbt(["run", "--full-refresh", "-s", "added"])) == 1
        assert sorted(warnings) == ["check", "primary_key", "unique"]
        assert len(run_dbt(["run", "-s", "added"])) == 1
        assert rows(project, "select id from $s.added") == [(1,), (1,)]


class TestTableSettings:
    @pytest.fixture(scope="class")
    def models(self):
        config = "config(materialized='{}', partitioned_by=['month(made)', 'bucket(4, id)'], sorted_by='name desc', table_properties={{'write.parquet.compression-codec': 'zstd', 'history.expire.min-snapshots-to-keep': 3}})"
        return {
            "whole.sql": "{{ " + config.format("table") + " }}" + ROWS,
            "grown.sql": "{{ " + config.format("incremental") + " }}" + ROWS,
            "agreed.sql": "{{ " + config.format("table") + " }}" + ROWS,
            "schema.yml": """
models:
  - name: agreed
    config: {contract: {enforced: true}}
    columns:
      - {name: id, data_type: integer, constraints: [{type: not_null}]}
      - {name: name, data_type: varchar}
      - {name: made, data_type: timestamp}
""",
        }

    def test_settings(self, project):
        # Twice, since a table with a sort order is replaced by one that has it too.
        for _ in range(2):
            assert len(run_dbt(["run"])) == 3
            for table in ("whole", "grown", "agreed"):
                partitions = rows(project, f'select distinct "partition"::varchar from $s.{table}.files order by all')
                assert len(partitions) == 2, partitions
                ((file,),) = rows(project, f"select file from $s.{table}.metadata_log_entries order by timestamp desc limit 1")
                if file.startswith("s3://"):
                    continue  # A real catalog, which only gives its keys to the engine.
                with open(file.removeprefix("file://")) as f:
                    metadata = json.load(f)
                kept = metadata["properties"]
                assert kept["write.parquet.compression-codec"] == "zstd" and kept["history.expire.min-snapshots-to-keep"] == "3"
                (order,) = [o["fields"] for o in metadata["sort-orders"] if o["order-id"] == metadata["default-sort-order-id"]]
                assert [(key["direction"], key["transform"]) for key in order] == [("desc", "identity")]


class TestSwitch:
    @pytest.fixture(scope="class")
    def models(self):
        return {"m.sql": "select 1 as id", "above.sql": "select * from {{ ref('m') }}"}

    def test_switch(self, project):
        relation = project.adapter.Relation.create(database=project.database, schema=project.test_schema)
        for n, kind in enumerate(("view", "table", "view", "incremental", "table", "view")):
            write_file(f"{{{{ config(materialized='{kind}') }}}} select {n} as id", project.project_root, "models", "m.sql")
            assert len(run_dbt(["run"])) == 2
            assert rows(project, "select * from $s.above") == [(n,)]
            with get_connection(project.adapter):
                kinds = {r.identifier: str(r.type) for r in project.adapter.list_relations_without_caching(relation)}
            assert kinds == {"above": "view", "m": "view" if kind == "view" else "table"}

    def test_a_wrong_view_leaves_the_table(self, project):
        write_file("{{ config(materialized='table') }} select 7 as id", project.project_root, "models", "m.sql")
        run_dbt(["run", "-s", "m"])
        write_file("select nothing as id", project.project_root, "models", "m.sql")
        run_dbt(["run", "-s", "m"], expect_pass=False)
        assert rows(project, "select * from $s.m") == [(7,)]


INCREMENTAL = """{{{{ config(materialized='incremental', {}) }}}}
{{% if is_incremental() %}} select * from (values (2, 'new'), (3, 'new')) t(id, name)
{{% else %}} select * from (values (1, 'old'), (2, 'old')) t(id, name) {{% endif %}}"""


class TestStrategies:
    @pytest.fixture(scope="class")
    def models(self):
        return {
            "appended.sql": INCREMENTAL.format("incremental_strategy='append'"),
            "merged.sql": INCREMENTAL.format("unique_key='id'"),
            "deleted.sql": INCREMENTAL.format("unique_key=['id'], incremental_strategy='delete+insert'"),
            "limited.sql": INCREMENTAL.format("unique_key='id', incremental_strategy='delete+insert', incremental_predicates=['DBT_INTERNAL_DEST.id > 2']"),
        }

    def test_strategies(self, project):
        run_dbt(["run"])
        before = {name: len(snapshots(project, name)) for name in ("appended", "merged")}
        run_dbt(["run"])
        both = [(1, "old"), (2, "new"), (2, "old"), (3, "new")]
        for name, expected in {"appended": both, "merged": [both[0], both[1], both[3]], "deleted": [both[0], both[1], both[3]], "limited": both}.items():
            assert rows(project, f"select * from $s.{name} order by all") == expected, name
        for name, count in before.items():
            assert len(snapshots(project, name)) == count + 1, f"{name} isn't one commit"

    def test_no_copies_stay(self, project):
        assert rows(project, "select table_name from information_schema.tables where table_schema = '$s' and table_name like '%dbt_tmp%'") == []


class TestFreshness:
    @pytest.fixture(scope="class")
    def models(self):
        return {
            "sources.yml": """
sources:
  - name: raw
    schema: "{{ target.schema }}"
    config: {freshness: {warn_after: {count: 1, period: day}}}
    tables: [{name: events}]
"""
        }

    def test_freshness_from_metadata(self, project):
        project.run_sql("create table {schema}.events as select 1 as id")
        (result,) = run_dbt(["source", "freshness"])
        assert result.status == "pass" and result.age < 3600


class TestGrants:
    @pytest.fixture(scope="class")
    def models(self):
        return {"m.sql": "{{ config(grants={'select': ['someone']}) }} select 1 as id"}

    def test_grants_are_refused(self, project):
        (result,) = run_dbt(["run"], expect_pass=False)
        assert "has no `grants`" in result.message


def test_debug(project):
    run_dbt(["debug"])


# ---- Without an engine ----


@pytest.mark.parametrize(
    "sql, verbs",
    [
        ("select 1", ["SELECT"]),
        ("select ';', \"a;b\", $$;$$, $x$ ; $$ ; $x$, e'\\';' -- ;\n; /* ; */ insert into t values (1);", ["SELECT", "INSERT"]),
        ("create or replace temp table t as select 1; ; comment on column a.b is 'x;'", ["CREATE TABLE", "COMMENT COLUMN"]),
        ("  -- nothing\n ;", []),
        ("'it''s; one' ; (select 2)", ["", "SELECT"]),
    ],
)
def test_split(sql, verbs):
    assert [s.verb for s in split(sql)] == verbs


def test_split_keeps_lines():
    assert split("select 1;\n\n select x")[1].sql.count("\n") == 2


@pytest.mark.parametrize(
    "profile, message",
    [
        ({}, "needs a `database`"),
        ({"folder": "a", "url": "http://x"}, "exclude each other"),
        ({"url": "http://x", "database": "lake", "memory": 100}, "`memory` is for an embedded engine"),
        ({"folder": "a", "token": "t"}, "belong to a server's `url`"),
        ({"folder": "a", "database": "b"}, "always iceberg"),
    ],
)
def test_wrong_profiles(profile, message):
    with pytest.raises(DbtRuntimeError, match=message):
        IcebloodCredentials.from_dict({"schema": "s", **profile})


def test_keys_stay_out_of_debug():
    key = "k3y"
    c = IcebloodCredentials.from_dict(
        {
            "schema": "s",
            "attach": [{"path": "w", "alias": "lake", "options": {"token": key}}],
            "secrets": [{"name": "it's", "type": "s3", "secret": key}],
        }
    )
    assert c.database == "lake"
    assert key not in str(list(c.connection_info()))
    assert c.session_sql() == ["CREATE SECRET \"it's\" (type 's3', secret 'k3y')", "ATTACH 'w' AS \"lake\" (type 'iceberg', token 'k3y')", 'USE "lake"']
