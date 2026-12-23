"""A stand-in for a collector."""
import gzip, http.server, threading, time


class Sink:
    """An HTTP server that keeps what it is sent, and answers as `status` and `wait` say."""
    def __init__(self, status=200, wait=0, headers=()):
        sink = self
        self.got, self.status, self.wait = [], [status] if isinstance(status, int) else list(status), wait

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                if self.headers.get("content-encoding") == "gzip": body = gzip.decompress(body)
                sink.got.append((self.path, dict(self.headers), body))
                time.sleep(sink.wait)
                self.send_response(sink.status.pop(0) if len(sink.status) > 1 else sink.status[0])
                for k, v in headers: self.send_header(k, v)
                self.send_header("content-length", "0")
                self.end_headers()

            def log_message(self, *a): pass
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
