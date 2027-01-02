"""A proxy in front of a worker that shows its requests to a test and can cut its answers short."""
from contextlib import contextmanager
import http.client
import http.server
import threading

from distributed_worker_tests import MARKER


@contextmanager
def gateway(address, owner, cut):
    """Calls cut(owner, path, body, headers) for each answer of the worker. If it returns true the last byte is lost."""
    class Gate(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True

        def forward(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            conn = http.client.HTTPConnection(address, timeout=60)
            try:
                conn.request(self.command, self.path, body=body, headers=dict(self.headers))
                response = conn.getresponse()
                data = response.read()
            finally:
                conn.close()
            self.send_response(response.status)
            for k, v in response.getheaders():
                if k.lower() not in ("content-length", "connection", "transfer-encoding"):
                    self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if response.status == 200 and cut(owner, self.path, body, self.headers):
                self.close_connection = True
                data = data[:-1]
            self.wfile.write(data)

        def handle(self):
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError, ConnectionRefusedError):
                pass  # A test may stop a worker, or the coordinator may cancel sibling requests.

        do_GET = do_POST = do_DELETE = forward

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gate) as proxy:
        thread = threading.Thread(target=proxy.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{proxy.server_port}"
        finally:
            proxy.shutdown()
            thread.join()
