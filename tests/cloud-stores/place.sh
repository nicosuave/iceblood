# Sourced by the shell scripts: where they keep their data, and the binary they run.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); T=${ICEBLOOD_TESTS:-${TMPDIR:-/tmp}/iceblood-tests}/cloud; BIN=$(realpath "${BIN:-./iceblood}")
cd "$HERE"; mkdir -p "$T/emptyhome"
# A port nobody listens on, below those the system hands out by itself.
free_port() { python3 -c "
import random,socket
while True:
    p=random.randrange(12000,30000)
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try: s.bind(('127.0.0.1',p)); print(p); break
        except OSError: pass"; }
