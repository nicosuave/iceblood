from dataclasses import dataclass, field
from typing import Optional

from dbt.adapters.base.relation import BaseRelation
from dbt.adapters.contracts.relation import Policy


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


@dataclass(frozen=True, eq=False, repr=False)
class FolderRelation(IcebloodRelation):
    """A folder is one database, so names go without it. iceblood 0.1 takes full names only in some statements there."""

    include_policy: Policy = field(default_factory=lambda: Policy(database=False))
