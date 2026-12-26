"""dbt's adapter tests that state what Postgres does, restated for iceblood. Everything else of these tests stays as it is.

CHANGED has the classes with other fixtures or expectations, by name. The calls of `reworded` change a text in dbt's own fixtures."""

import importlib
import os
import re
import sys

import pytest
from dbt.tests.adapter.basic import expected_catalog as catalogs
from dbt.tests.adapter.basic.test_docs_generate import BaseDocsGenerate, BaseDocsGenReferences
from dbt.tests.adapter.catalog import files
from dbt.tests.adapter.catalog.relation_types import CatalogRelationTypes
from dbt.tests.adapter.constraints import test_constraints as constraints
from dbt.tests.adapter.dbt_show.test_dbt_show import BaseShowDoesNotHandleDoubleLimit
from dbt.tests.adapter.ephemeral.test_ephemeral import BaseEphemeralMulti, BaseEphemeralNested
from dbt.tests.adapter.hooks import test_model_hooks as model_hooks
from dbt.tests.adapter.hooks import test_run_hooks as run_hooks
from dbt.tests.adapter.incremental import test_incremental_microbatch as microbatch
from dbt.tests.adapter.simple_copy.test_copy_uppercase import BaseSimpleCopyUppercase
from dbt.tests.adapter.simple_seed import seeds
from dbt.tests.adapter.simple_seed import test_seed as seed
from dbt.tests.adapter.simple_snapshot import test_various_configs as snapshots
from dbt.tests.adapter.utils.test_timestamps import BaseCurrentTimestamps
from dbt.tests.util import AnyInteger, check_relations_equal, run_dbt

CHANGED = {}


def changed(c):
    CHANGED[c.__name__] = c
    return c


def reworded(module, name, *changes):
    m = importlib.import_module(f"dbt.tests.adapter.{module}")
    text = getattr(m, name)
    for old, new in changes:
        assert old in text, f"{module}.{name} has no {old!r} any more"
        text = text.replace(old, new)
    setattr(m, name, text)


def without_database(x):
    """`x`, or the texts in it, naming tables as `{schema}.name` instead of `{database}.{schema}.name`."""
    if isinstance(x, str):
        return re.sub(r"(\{database\}|\{\{ *target\.database *\}\})\.", "", x)
    if isinstance(x, (list, tuple)):
        return type(x)(map(without_database, x))
    return {k: without_database(v) for k, v in x.items()} if type(x) is dict else x


def name_without_database():
    """For a folder, where iceblood 0.1 takes full names only in some statements. The adapter leaves the database out there too."""
    for name, m in list(sys.modules.items()):
        if name.startswith("dbt.tests.adapter."):
            for key, value in list(vars(m).items()):
                if not key.startswith("__") and isinstance(value, (str, list, tuple, dict)):
                    setattr(m, key, without_database(value))


def original(fixture):
    """The function that a fixture was made of."""
    return getattr(fixture, "_fixture_function", None) or fixture.__pytest_wrapped__.obj


# ---- Texts ----

# '..-0' isn't an offset, in DuckDB either.
reworded("incremental.test_incremental_microbatch", "_input_model_sql", ("-0'", "'"))
reworded("sample_mode.fixtures", "input_model_sql", ("-0'", "'"))
# Dates are written as in ISO 8601.
reworded(
    "utils.fixture_get_intervals_between", "models__test_get_intervals_between_sql", ("09/01/2023", "2023-09-01"), ("09/12/2023", "2023-09-12")
)
# Iceberg has column defaults since format version 3.
ALTER = "alter table {database}.{schema}.src_customers "
reworded("simple_snapshot.test_ephemeral_snapshot_hard_deletes", "_source_alter_sql", (ALTER, f"{ALTER}set ('format-version' = '3');\n{ALTER}"))
reworded(
    "simple_seed.fixtures",
    "properties__schema_yml",
    ("type: text", "type: VARCHAR"),
    ("type: date", "type: DATE"),
    ("type: integer", "type: INTEGER"),
    ("type: boolean", "type: BOOLEAN"),
    ("type: timestamp without time zone", "type: TIMESTAMP"),
)

# ---- Names of types, and what `docs generate` finds ----

TYPES = {"id_type": "INTEGER", "text_type": "VARCHAR", "time_type": "TIMESTAMP", "view_type": "VIEW", "table_type": "BASE TABLE"}
ROWS = {
    "has_stats": {**catalogs.no_stats()["has_stats"], "value": True},
    "row_count": {"id": "row_count", "label": "Rows", "value": AnyInteger(), "description": "Rows in the current snapshot", "include": True},
}


@changed
class BaseDocsGenerate(BaseDocsGenerate):
    @pytest.fixture(scope="class")
    def expected_catalog(self, project):
        return catalogs.base_expected_catalog(project, role=None, model_stats=catalogs.no_stats(), seed_stats=ROWS, **TYPES)


@changed
class BaseDocsGenReferences(BaseDocsGenReferences):
    @pytest.fixture(scope="class")
    def expected_catalog(self, project):
        return catalogs.expected_references_catalog(project, role=None, bigint_type="BIGINT", model_stats=ROWS, view_summary_stats=catalogs.no_stats(), **TYPES)


@changed
class CatalogRelationTypes(CatalogRelationTypes):
    """Without the materialized view."""

    @pytest.fixture(scope="class", autouse=True)
    def models(self):
        yield {"my_table.sql": files.MY_TABLE, "my_view.sql": files.MY_VIEW}

    @pytest.mark.parametrize("node_name,relation_type", [("seed.test.my_seed", "BASE TABLE"), ("model.test.my_table", "BASE TABLE"), ("model.test.my_view", "VIEW")])
    def test_relation_types_populate_correctly(self, docs, node_name, relation_type):
        super().test_relation_types_populate_correctly(docs, node_name, relation_type)


@changed
class BaseCurrentTimestamps(BaseCurrentTimestamps):
    @pytest.fixture(scope="class")
    def expected_schema(self):
        return {
            "current_timestamp": "TIMESTAMP WITH TIME ZONE",
            "current_timestamp_in_utc_backcompat": "TIMESTAMP",
            "current_timestamp_backcompat": "TIMESTAMP",
        }

    @pytest.fixture(scope="class")
    def expected_sql(self):
        return None


# ---- Constraints: FOREIGN KEY is the only one that iceblood refuses ----


class Typed:
    @pytest.fixture
    def string_type(self):
        return "VARCHAR"

    @pytest.fixture
    def data_types(self, schema_int_type, int_type, string_type):
        return [
            ["1", schema_int_type, int_type],
            ["'1'", string_type, string_type],
            ["true", "bool", "BOOL"],
            ["'2013-11-03 00:00:00-07'::timestamptz", "timestamptz", "TIMESTAMP WITH TIME ZONE"],
            ["'2013-11-03 00:00:00-07'::timestamp", "timestamp", "TIMESTAMP"],
            ["ARRAY['a','b','c']", "text[]", "VARCHAR[]"],
            ["ARRAY[1,2,3]", "int[]", "INTEGER[]"],
            ["'1'::numeric", "numeric", "DECIMAL"],
        ]


@changed
class BaseTableConstraintsColumnsEqual(Typed, constraints.BaseTableConstraintsColumnsEqual):
    pass


@changed
class BaseViewConstraintsColumnsEqual(Typed, constraints.BaseViewConstraintsColumnsEqual):
    pass


@changed
class BaseIncrementalConstraintsColumnsEqual(Typed, constraints.BaseIncrementalConstraintsColumnsEqual):
    pass


INSERT = """;
insert into <model_identifier> (id, color, date_day)
select id, color, date_day from (
    -- depends_on: <foreign_key_model_identifier>
    select 'blue' as color, 1 as id, '2019-01-01' as date_day
) as model_subq
"""


class OnColumns:
    @pytest.fixture(scope="class")
    def expected_sql(self):
        columns = "id integer not null primary key check ((id > 0)) check (id >= 1) unique, color varchar, date_day varchar"
        return f"create or replace table <model_identifier> ({columns})" + INSERT


@changed
class BaseConstraintsRuntimeDdlEnforcement(OnColumns, constraints.BaseConstraintsRuntimeDdlEnforcement):
    pass


@changed
class BaseIncrementalConstraintsRuntimeDdlEnforcement(OnColumns, constraints.BaseIncrementalConstraintsRuntimeDdlEnforcement):
    pass


@changed
class BaseModelConstraintsRuntimeEnforcement(constraints.BaseModelConstraintsRuntimeEnforcement):
    @pytest.fixture(scope="class")
    def expected_sql(self):
        return """
create or replace table <model_identifier> (id integer not null, color varchar, date_day varchar,
    check ((id > 0)), check (id >= 1), primary key (id), constraint strange_uniqueness_requirement unique (color, date_day))
""" + INSERT


@changed
class BaseConstraintQuotedColumn(constraints.BaseConstraintQuotedColumn):
    @pytest.fixture(scope="class")
    def expected_sql(self):
        return """
create or replace table <model_identifier> (id integer not null, "from" varchar not null, date_day varchar, check (("from" = 'blue')));
insert into <model_identifier> (id, "from", date_day)
select id, "from", date_day from (select 'blue' as "from", 1 as id, '2019-01-01' as date_day) as model_subq
"""


class NotNull:
    @pytest.fixture(scope="class")
    def expected_error_messages(self):
        return ["column id can't be null"]


@changed
class BaseConstraintsRollback(NotNull, constraints.BaseConstraintsRollback):
    pass


@changed
class BaseIncrementalConstraintsRollback(NotNull, constraints.BaseIncrementalConstraintsRollback):
    pass


# ---- Hooks ----

HOOKS_TABLE = """create or replace table {schema}.%s (
    test_state varchar, target_dbname varchar, target_host varchar, target_name varchar, target_schema varchar, target_type varchar,
    target_user varchar, target_pass varchar, target_threads integer, run_started_at varchar, invocation_id varchar, thread_id varchar)"""


def checked(ctx, state, project):
    """A target has no user, password or host here."""
    assert (ctx["test_state"], ctx["target_name"], ctx["target_type"]) == (state, "default", "iceblood")
    assert (ctx["target_schema"], ctx["target_threads"]) == (project.test_schema, 4)
    assert ctx["run_started_at"] and ctx["invocation_id"]
    assert re.match("Thread-|MainThread", ctx["thread_id"])


class Hooked:
    @pytest.fixture(scope="class", autouse=True)
    def setUp(self, project):
        project.run_sql(HOOKS_TABLE % "on_model_hook")

    def check_hooks(self, state, project, host, count=1):
        for ctx in self.get_ctx_vars(state, count=count, project=project):
            checked(ctx, state, project)


def without_vacuum(base):
    """The hooks outside of transactions run VACUUM, which iceblood lacks. A query takes its place."""

    def replaced(x):
        if isinstance(x, dict):
            return {k: replaced(v) for k, v in x.items()}
        if isinstance(x, list):
            return [replaced(v) for v in x]
        return x.replace("vacuum ", "select count(*) from ") if isinstance(x, str) else x

    @pytest.fixture(scope="class")
    def project_config_update(self):
        return replaced(original(base.project_config_update)(self))

    return changed(type(base.__name__, (Hooked, base), {"project_config_update": project_config_update}))


without_vacuum(model_hooks.BasePrePostModelHooks)
without_vacuum(model_hooks.BasePrePostModelHooksInConfigWithCount)


@changed
class BaseHookRefs(Hooked, model_hooks.BaseHookRefs):
    pass


@changed
class BasePrePostModelHooksInConfig(Hooked, model_hooks.BasePrePostModelHooksInConfig):
    pass


@changed
class BasePrePostModelHooksInConfigKwargs(Hooked, model_hooks.BasePrePostModelHooksInConfigKwargs):
    pass


@changed
class BasePrePostRunHooks(run_hooks.BasePrePostRunHooks):
    @pytest.fixture(scope="function")
    def setUp(self, project):
        project.run_sql(HOOKS_TABLE % "on_run_hook")
        for name in ("schemas", "db_schemas"):
            project.run_sql(f"drop table if exists {project.test_schema}.{name}")
        os.environ["TERM_TEST"] = "TESTING"

    def check_hooks(self, state, project, host):
        checked(self.get_ctx_vars(state, project), state, project)


# ---- Seeds ----


class Kept:
    """A seed is replaced in one commit, so the views on it stay. Postgres drops them with it."""

    def _check_relation_end_state(self, run_result, project, exists):
        super()._check_relation_end_state(run_result, project, exists=True)


@changed
class BaseBasicSeedTests(Kept, seed.BaseBasicSeedTests):
    pass


@changed
class BaseSeedConfigFullRefreshOn(Kept, seed.BaseSeedConfigFullRefreshOn):
    pass


@changed
class BaseSimpleSeedWithBOM(seed.BaseSimpleSeedWithBOM):
    @pytest.fixture(scope="class", autouse=True)
    def setUp(self, project):
        project.run_sql(seeds.seeds__expected_sql)
        (project.project_root / "seeds" / "seed_bom.csv").write_text(seeds.seed__actual_csv, encoding="utf-8-sig")


@changed
class BaseSeedWithWrongDelimiter(seed.BaseSeedWithWrongDelimiter):
    def test_seed_with_wrong_delimiter(self, project):
        assert "found `|`" in run_dbt(["seed"], expect_pass=False).results[0].message


# ---- Snapshots ----


@changed
class BaseSnapshotDbtValidToCurrent(snapshots.BaseSnapshotDbtValidToCurrent):
    """Reads the snapshot in a certain order. The test takes that of the inserts for granted."""

    @pytest.fixture(autouse=True)
    def ordered(self, monkeypatch):
        run = snapshots.run_sql_with_adapter
        order = " order by row_number() over (partition by id order by test_valid_from), id"
        monkeypatch.setattr(snapshots, "run_sql_with_adapter", lambda adapter, sql, fetch: run(adapter, sql + order, fetch))


# ---- The SQL that is run ----


def placed(project):
    """The schema as the adapter writes it, without the database in a folder."""
    return str(project.adapter.Relation.create(database=project.database, schema="test_test_adapter").include(identifier=False))


def ran(model):
    with open(f"target/run/test/models/{model}.sql") as f:
        return "".join(re.sub(r"\d+", "", f.read()).split())


@changed
class BaseEphemeralMulti(BaseEphemeralMulti):
    def test_ephemeral_multi(self, project):
        run_dbt(["seed"])
        assert len(run_dbt(["run"])) == 3
        for name in ("dependent", "double_dependent", "super_dependent"):
            check_relations_equal(project.adapter, ["seed", name])
        assert ran("double_dependent") == "".join(
            f"""create or replace view {placed(project)}."double_dependent" as (
            with __dbt__cte__base as (select * from test_test_adapter.seed), __dbt__cte__base_copy as (select * from __dbt__cte__base)
            -- base_copy just pulls from base. Make sure the listed
            -- graph of CTEs all share the same dbt_cte__base cte
            select * from __dbt__cte__base where gender = 'Male'
            union all
            select * from __dbt__cte__base_copy where gender = 'Female')""".split()
        )


@changed
class BaseEphemeralNested(BaseEphemeralNested):
    def test_ephemeral_nested(self, project):
        assert len(run_dbt(["run"])) == 2
        at = placed(project)
        assert ran("root_view") == "".join(
            f"""create or replace view {at}."root_view" as (
            with __dbt__cte__ephemeral_level_two as (select * from {at}."source_table"),
            __dbt__cte__ephemeral as (select * from __dbt__cte__ephemeral_level_two)
            select * from __dbt__cte__ephemeral)""".split()
        )


# ---- Others ----


@changed
class BaseMicrobatch(microbatch.BaseMicrobatch):
    @pytest.fixture(scope="class")
    def insert_two_rows_sql(self, project):
        return original(microbatch.BaseMicrobatch.insert_two_rows_sql)(self, project).replace("-0'", "'")


@changed
class BaseShowDoesNotHandleDoubleLimit(BaseShowDoesNotHandleDoubleLimit):
    """The query is a subquery of the one with the limit, so it may have a limit itself."""

    def test_double_limit_throws_syntax_error(self, project):
        assert len(run_dbt(["show", "--limit", "1", "--inline", "select 1 limit 2"])) == 1


@changed
class BaseSimpleCopyUppercase(BaseSimpleCopyUppercase):
    @pytest.fixture(scope="class")
    def dbt_profile_target(self, place):
        return {"type": "iceblood", "threads": 4, **place}
