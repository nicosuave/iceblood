from dbt.adapters.base import AdapterPlugin
from dbt.include import iceblood

from .connections import IcebloodConnectionManager  # noqa: F401
from .credentials import IcebloodCredentials
from .impl import IcebloodAdapter

Plugin = AdapterPlugin(adapter=IcebloodAdapter, credentials=IcebloodCredentials, include_path=iceblood.PACKAGE_PATH)
