from dataclasses import dataclass

from dbt.adapters.base.column import Column


@dataclass
class IcebloodColumn(Column):
    """Types are what DESCRIBE calls them, with the precision and the fields inside the name."""

    TYPE_LABELS = {"STRING": "VARCHAR", "TEXT": "VARCHAR", "TIMESTAMP": "TIMESTAMP", "FLOAT": "DOUBLE", "INTEGER": "INTEGER"}

    @property
    def data_type(self) -> str:
        return self.dtype

    def _is(self, *names: str) -> bool:
        return self.dtype.upper().split("(")[0] in names

    def is_string(self) -> bool:
        return self._is("VARCHAR", "TEXT", "STRING", "CHAR", "CHARACTER VARYING")

    def is_float(self) -> bool:
        return self._is("FLOAT", "DOUBLE", "REAL")

    def is_integer(self) -> bool:
        return self._is("INTEGER", "BIGINT", "HUGEINT", "INT", "SMALLINT", "TINYINT")

    def is_numeric(self) -> bool:
        return self._is("DECIMAL", "NUMERIC") and not self.dtype.endswith("]")

    def string_size(self) -> int:
        return 256

    def can_expand_to(self, other_column: Column) -> bool:
        return False

    @classmethod
    def string_type(cls, size: int) -> str:
        return "VARCHAR"
