"""TLS and tokens. The second argument is the CA's certificate; the token is `sesame`."""
import sys

from common import *

trust = {"adbc.iceblood.ca_file": sys.argv[2]}
refuse("a CA that isn't trusted", lambda: connect(**{"adbc.iceblood.token": "sesame"}), "TLS handshake failed", "UnknownIssuer")
refuse("no token", lambda: connect(**trust), "UNAUTHENTICATED", "28000")
refuse("a wrong token", lambda: connect(**trust, **{"adbc.iceblood.token": "x"}), "UNAUTHENTICATED", "28000")
refuse("no CA file", lambda: connect(**{"adbc.iceblood.ca_file": "/nope"}), "can't be read")
refuse("a CA file without a certificate", lambda: connect(**{"adbc.iceblood.ca_file": __file__}), "has no certificate")
conn = connect(**trust, **{"adbc.iceblood.token": "sesame"})
check("one row", lambda: alive(conn))


def large():
    t = query(conn, sys.argv[3] if len(sys.argv) > 3 else "big 1000000")
    return f"{t.num_rows} rows"


check("a large result", large)
check("again, on open connections", large)
conn.close()
finish()
