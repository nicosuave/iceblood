"""What the driver says it can do, for the validation suite of the ADBC Driver Foundry.

A feature is declared only if it works. What isn't there stays `False`, and the suite then skips its tests and the
generated page shows it as unsupported.
"""

import os
import re
from pathlib import Path

from adbc_drivers_validation import model, quirks

# With an address, the tables are a server's. The driver calls its catalog `remote`.
URL = os.environ.get("ICEBLOOD_URL", "")
OPTIONS = {"uri": URL} if URL else {"adbc.iceblood.folder": model.FromEnv("ICEBLOOD_FOLDER"), "adbc.iceblood.init": "none"}


class IcebloodQuirks(model.DriverQuirks):
    name = "iceblood"
    driver = "adbc_driver_iceblood"
    driver_name = "ADBC iceblood driver"
    vendor_name = "iceblood"
    vendor_version = re.compile(r"^\d+\.\d+\.\d+(-dev\d+)?$")
    short_version = "0.5"
    features = model.DriverFeatures(
        connection_get_table_schema=True,
        connection_get_statistics=False,
        connection_set_current_catalog=True,
        connection_set_current_schema=True,
        connection_transactions=True,
        current_catalog="remote" if URL else "iceberg",
        current_schema="main",
        secondary_schema="second",
        secondary_catalog="other",
        secondary_catalog_schema="main",
        get_objects=True,
        get_objects_constraints_check=True,
        # FOREIGN KEY isn't part of iceblood's SQL.
        get_objects_constraints_foreign=False,
        get_objects_constraints_primary=True,
        get_objects_constraints_unique=True,
        get_objects_tabletypes_filter=True,
        metadata_type_name=False,
        statement_bind=True,
        statement_bulk_ingest=True,
        statement_bulk_ingest_catalog=True,
        statement_bulk_ingest_schema=True,
        statement_bulk_ingest_temporary=True,
        statement_execute_schema=True,
        statement_get_parameter_schema=True,
        statement_prepare=True,
        statement_rows_affected=True,
        statement_rows_affected_ddl=True,
        supported_xdbc_fields=["xdbc_nullable", "xdbc_is_nullable"],
    )
    setup = model.DriverSetup(database=OPTIONS)

    @property
    def queries_paths(self) -> tuple[Path]:
        return (Path(__file__).parent.parent / "queries",)

    def is_table_not_found(self, table_name: str | None, error: Exception) -> bool:
        return getattr(error, "sqlstate", None) == "42P01"

    @property
    def sample_ddl_constraints(self) -> list[str]:
        return [
            "CREATE TABLE constraint_check (a INT, b INT, CHECK (a > 0), CHECK (a > b))",
            "CREATE TABLE constraint_unique (a INT, b INT, c INT, UNIQUE (a), UNIQUE (c, b))",
            "CREATE TABLE constraint_primary (a INT, b INT, PRIMARY KEY (a))",
            "CREATE TABLE constraint_primary_multi (a INT, b INT, PRIMARY KEY (b, a))",
            "CREATE TABLE constraint_primary_multi2 (a INT, b INT, PRIMARY KEY (a, b))",
        ]

    def split_statement(self, statement: str) -> list[str]:
        # With a dialect, the function rewrites the statements too: TIME(3), which iceblood refuses, would become TIME.
        return quirks.split_statement(statement)

    def qualify_temp_table(self, cursor, name: str) -> list[str]:
        return ["temp", "main", name]


QUIRKS = [IcebloodQuirks()]


def get_quirks(version: str, *, vendor: str = "iceblood") -> IcebloodQuirks:
    return QUIRKS[0]
