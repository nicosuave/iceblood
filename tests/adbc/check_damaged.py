"""Results with random bytes changed. The driver must refuse them or pass on data within its bounds.

It trusts what a server says about values (UTF-8, null counts), so pyarrow may still object to those.
A crash of this process is the failure to look for. The second argument is how many seconds to run.
"""
import collections
import faulthandler
import re
import sys
import time

import pyarrow as pa

from common import *

faulthandler.enable()
conn = connect()
outcomes = collections.Counter()
end = time.time() + float(sys.argv[2] if len(sys.argv) > 2 else 20)
n = 0
while time.time() < end:
    n += 1
    try:
        query(conn, f"types damaged {n}", compression=["none", "lz4", "zstd"][n % 3])
        outcomes["read"] += 1
    except pa.ArrowInvalid as e:
        outcomes["passed on: " + re.sub(r"-?\d+", "N", str(e))[:90]] += 1
    except Exception as e:
        text = re.sub(r"\d+", "N", str(e))[:90]
        outcomes["refused: " + text] += 1
        if "failed inside" in text:
            report(False, f"seed {n}", e)
for outcome, count in outcomes.most_common():
    print(f"{count:6} {outcome}")
check(f"a sound query after {n} damaged ones", lambda: alive(conn))
conn.close()
finish()
