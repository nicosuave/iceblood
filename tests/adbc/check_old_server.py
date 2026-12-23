"""A server without parameters, which is standin.py with STANDIN_OLD=1."""
from common import *

conn = connect()
refuse("parameters", lambda: query(conn, "select ?", [1]), "too old")
check("one row", lambda: alive(conn))
conn.close()
finish()
