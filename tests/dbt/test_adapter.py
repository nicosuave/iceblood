"""dbt's own test suite for adapters. Every class of it that has tests is run, so that a new version's new ones are found, except for those in
SKIPPED. overrides.py has what differs from Postgres."""

import importlib
import os
import pathlib

import dbt.tests.adapter
import pytest
from overrides import CHANGED, name_without_database

GRANTS = "the catalog has the permissions, GRANT isn't SQL that iceblood has"
PYTHON = "Python models aren't supported"
CLONE = "Iceberg has no copy of a table that shares its files"
# By class, by class and method, or by folder.
SKIPPED = {
    "grants/": GRANTS,
    "python_model/": PYTHON,
    "functions/": "functions last as long as a connection, so models of type function aren't supported",
    "materialized_view/": "Iceberg has no materialized views",
    "SimpleCopyBase.test_simple_copy_with_materialized_views": "Iceberg has no materialized views",
    "BaseClonePossible": CLONE,
    "BaseCloneSameSourceAndTarget": CLONE,
    "BaseRunOperationRollsBackOnFailure": "each statement of a run-operation commits, as an Iceberg catalog has no DDL across tables in a transaction",
    "BaseGetCatalogForSingleRelation": "optional: get_catalog_for_single_relation isn't implemented",
    "BaseEscapeSingleQuotesBackslash": "the other way to escape quotes: BaseEscapeSingleQuotesQuote is ours",
    "BaseCurrentTimestampNaive": "the other kind of clock: BaseCurrentTimestampAware is ours",
}
# These have tests, but no models of their own. The classes made from them do.
ABSTRACT = {"BaseArrayUtils", "BaseCachingTest", "BaseConstraintsColumnsEqual", "BaseContractSqlHeader", "BaseDataTypeMacro", "StoreTestFailuresAsBase"}


def found():
    """Every class with tests, by file and name. The `Test` classes there are the same ones, set up for Postgres."""
    root = pathlib.Path(dbt.tests.adapter.__path__[0])
    # Not pkgutil: some of the folders have no __init__.py.
    for path in sorted(root.rglob("*.py")):
        module = ".".join(["dbt.tests.adapter", *path.relative_to(root).with_suffix("").parts])
        for name, c in vars(importlib.import_module(module)).items():
            if not isinstance(c, type) or c.__module__ != module or name.startswith("Test") or name.endswith("Mixin") or name in ABSTRACT:
                continue
            tests = [m for m in dir(c) if m.startswith("test_")]
            if tests:
                yield path.relative_to(root), name, c, tests


def nothing(self):
    """In place of a test that is skipped."""


unused = set(SKIPPED) | set(CHANGED)
for path, name, c, tests in found():
    if name in CHANGED:
        c = CHANGED[name]
        unused.discard(name)
    body = {"__module__": __name__}
    for key in (f"{path.parts[0]}/", name):
        if key in SKIPPED:
            body["pytestmark"] = [*getattr(c, "pytestmark", []), pytest.mark.skip(reason=SKIPPED[key])]
            unused.discard(key)
    for test in tests:
        if (key := f"{name}.{test}") in SKIPPED:
            body[test] = pytest.mark.skip(reason=SKIPPED[key])(nothing)
            unused.discard(key)
    made = type(f"Test_{path.stem.removeprefix('test_')}_{name}", (c,), body)
    globals()[made.__name__] = made
del c, made
assert not unused, f"dbt has no such tests any more: {unused}"
if os.environ["DBT_TESTS_ON"] == "folder":
    name_without_database()
