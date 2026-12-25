from dataclasses import dataclass
from typing import Optional

from dbt.adapters.base.relation import BaseRelation


@dataclass(frozen=True, eq=False, repr=False)
class IcebloodRelation(BaseRelation):
    # Subqueries need no alias, and one from dbt would come before the user's own.
    require_alias: bool = False
    # A query in place of a name, for a source that is read once.
    query: Optional[str] = None

    @classmethod
    def from_query(cls, query: str) -> "IcebloodRelation":
        return cls.create(query=query)

    def render(self) -> str:
        return super().render() if self.query is None else f"(\n{self.query}\n)"
