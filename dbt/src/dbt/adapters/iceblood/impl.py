import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Type, Union

import iceblood
from dbt.adapters.base import AdapterConfig, BaseRelation, available
from dbt.adapters.base.impl import ConstraintSupport
from dbt.adapters.capability import Capability, CapabilityDict, CapabilitySupport, Support
from dbt.adapters.sql import SQLAdapter
from dbt_common.contracts.constraints import ConstraintType
from dbt_common.exceptions import CompilationError, DbtRuntimeError

from .column import IcebloodColumn
from .connections import IcebloodConnectionManager
from .credentials import literal
from .relation import FolderRelation, IcebloodRelation

NO_TABLE = "42P01"
# The version of the engine that enforces PRIMARY KEY, UNIQUE and CHECK.
FIRST_WITH_KEYS = (0, 2)
SMALLEST_BIGINT, LARGEST_BIGINT = -(2**63), 2**63 - 1
SMALLEST_INTEGER, LARGEST_INTEGER = -(2**31), 2**31 - 1


@dataclass
class IcebloodConfig(AdapterConfig):
    partitioned_by: Optional[Union[str, List[str]]] = None
    partition_by: Optional[Union[str, List[str]]] = None
    sorted_by: Optional[Union[str, List[str]]] = None
    sort_by: Optional[Union[str, List[str]]] = None
    table_properties: Optional[Dict[str, Any]] = None


class IcebloodAdapter(SQLAdapter):
    ConnectionManager = IcebloodConnectionManager
    Relation = IcebloodRelation
    Column = IcebloodColumn
    AdapterSpecificConfigs = IcebloodConfig

    CONSTRAINT_SUPPORT = {
        ConstraintType.not_null: ConstraintSupport.ENFORCED,
        ConstraintType.check: ConstraintSupport.ENFORCED,
        ConstraintType.unique: ConstraintSupport.ENFORCED,
        ConstraintType.primary_key: ConstraintSupport.ENFORCED,
        ConstraintType.foreign_key: ConstraintSupport.NOT_SUPPORTED,
    }

    _capabilities = CapabilityDict(
        {
            Capability.SchemaMetadataByRelations: CapabilitySupport(support=Support.Full),
            Capability.TableLastModifiedMetadata: CapabilitySupport(support=Support.Full),
            Capability.MicrobatchConcurrency: CapabilitySupport(support=Support.Full),
        }
    )

    def __init__(self, config, mp_context) -> None:
        super().__init__(config, mp_context)
        if config.credentials.folder:
            self.Relation = FolderRelation

    @classmethod
    def date_function(cls) -> str:
        return "now()"

    def debug_query(self) -> None:
        """ATTACH contacts nobody, so `dbt debug` asks for the catalog's schemas."""
        self.execute(f"SELECT count(*) FROM information_schema.schemata WHERE catalog_name = {literal(self.config.credentials.database)}")

    def valid_incremental_strategies(self) -> List[str]:
        return ["append", "delete+insert", "merge", "microbatch"]

    # ---- For the macros ----

    @available
    def begin_transaction(self) -> None:
        """Statements up to `adapter.commit()` are one commit, or none if one of them fails."""
        self.connections.begin()

    @available
    def has_temp_tables(self) -> bool:
        """A server's requests don't share a session."""
        return not self.config.credentials.url

    @available
    def query_relation(self, sql: str) -> IcebloodRelation:
        return self.Relation.from_query(sql)

    @available
    def literal(self, value: Any) -> str:
        return "null" if value is None else literal(value)

    @available
    def seed_row(self, row: Sequence[Any]) -> str:
        """A row of VALUES. Everything is text, which INSERT casts to the columns' types."""
        return "(" + ", ".join("null" if value is None else literal(str(value)) for value in row) + ")"

    @available
    def config_list(self, name: str, value: Any) -> List[str]:
        """A config that is one expression or a list of them."""
        if value is None:
            return []
        items = [value] if isinstance(value, str) else value
        if not isinstance(items, (list, tuple)) or not all(isinstance(i, str) and i.strip() for i in items):
            raise CompilationError(f"`{name}` has to be a column or transform, or a list of them, not {value!r}")
        return list(items)

    # ---- Constraints ----

    def _constraint_rules(self) -> Type["IcebloodAdapter"]:
        """dbt renders constraints in class methods, but what is supported depends on the engine that the profile connects to."""
        # "0.2.0" from a server, "iceblood 0.2.0 (15bc42b0)" from an engine in this process.
        major, minor = re.search(r"(\d+)\.(\d+)", self.connections.get_thread_connection().handle.version).groups()
        return IcebloodAdapter if (int(major), int(minor)) >= FIRST_WITH_KEYS else AdapterWithoutKeys

    @available
    def render_raw_columns_constraints(self, raw_columns: Dict[str, Dict[str, Any]]) -> List[str]:  # type: ignore[override]
        return super(IcebloodAdapter, self._constraint_rules()).render_raw_columns_constraints(raw_columns)

    @available
    def render_raw_model_constraints(self, raw_constraints: List[Dict[str, Any]]) -> List[str]:  # type: ignore[override]
        return super(IcebloodAdapter, self._constraint_rules()).render_raw_model_constraints(raw_constraints)

    # ---- Columns ----

    def expand_column_types(self, goal: BaseRelation, current: BaseRelation) -> None:
        """Iceberg's strings have no length."""

    def get_columns_in_relation(self, relation: BaseRelation) -> List[IcebloodColumn]:
        try:
            return super().get_columns_in_relation(relation)
        except DbtRuntimeError as e:
            if isinstance(e.__cause__, iceblood.Error) and e.__cause__.sqlstate == NO_TABLE:
                return []
            raise

    @available.parse(lambda *a, **k: [])
    def get_column_schema_from_query(self, sql: str) -> List[IcebloodColumn]:
        _, table = self.execute(f"DESCRIBE {sql.strip()}", fetch=True)
        return [self.Column.create(row[0], row[1]) for row in table]

    # ---- Types of seeds ----

    @classmethod
    def convert_text_type(cls, agate_table, col_idx: int) -> str:
        return "varchar"

    @classmethod
    def convert_number_type(cls, agate_table, col_idx: int) -> str:
        import agate

        return "double" if agate_table.aggregate(agate.MaxPrecision(col_idx)) else cls.convert_integer_type(agate_table, col_idx)

    @classmethod
    def convert_integer_type(cls, agate_table, col_idx: int) -> str:
        values = [v for v in agate_table.columns[col_idx].values() if v is not None]
        low, high = min(values, default=0), max(values, default=0)
        if SMALLEST_INTEGER <= low and high <= LARGEST_INTEGER:
            return "integer"
        return "bigint" if SMALLEST_BIGINT <= low and high <= LARGEST_BIGINT else "decimal(38, 0)"

    @classmethod
    def convert_datetime_type(cls, agate_table, col_idx: int) -> str:
        return "timestamp"


class AdapterWithoutKeys(IcebloodAdapter):
    """For engines before FIRST_WITH_KEYS: dbt warns about these constraints and leaves them out."""

    CONSTRAINT_SUPPORT = {
        **IcebloodAdapter.CONSTRAINT_SUPPORT,
        ConstraintType.check: ConstraintSupport.NOT_SUPPORTED,
        ConstraintType.unique: ConstraintSupport.NOT_SUPPORTED,
        ConstraintType.primary_key: ConstraintSupport.NOT_SUPPORTED,
    }
