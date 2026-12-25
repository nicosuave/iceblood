#!/usr/bin/env python3
"""Puts nginx in front of `s3sim`, so that the engines read over HTTPS as from S3.

Usage: tls.py DIR [--port 9443] [--store 127.0.0.1:9100] [--cpu 3] [--workers 1]

Makes a throwaway authority and a certificate for localhost in DIR, writes nginx.conf there and starts nginx
on one core, or unpinned where there is no taskset, as on macOS. Pass `--tls localhost:9443 --ca DIR/ca.pem` to `bench run`. Stop it with `nginx -p DIR -c
DIR/nginx.conf -s stop`. Needs nginx and openssl. TLS 1.3 uses AES-128-GCM, as S3 does.

One core of nginx sends about 750 MB/s, so keep `--total-mbps` at 600 or less, or it is the bottleneck.
"""
import argparse
import os
import shutil
import socket
import subprocess

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("dir")
ap.add_argument("--port", type=int, default=9443)
ap.add_argument("--store", default="127.0.0.1:9100")
ap.add_argument("--cpu", default="3")
ap.add_argument("--workers", type=int, default=1)
a = ap.parse_args()
d = os.path.abspath(a.dir)
os.makedirs(d, exist_ok=True)


def openssl(*args):
    subprocess.run(["openssl", *args], cwd=d, check=True, stderr=subprocess.DEVNULL)


if not os.path.exists(f"{d}/server.pem"):
    openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", "ca.key",
            "-out", "ca.pem", "-days", "30", "-subj", "/CN=iceblood benchmark",
            "-addext", "keyUsage=critical,keyCertSign")
    openssl("req", "-newkey", "rsa:2048", "-nodes", "-keyout", "server.key", "-out", "server.csr", "-subj", "/CN=localhost")
    with open(f"{d}/server.ext", "w") as f:
        f.write("subjectAltName=DNS:localhost,IP:127.0.0.1\nbasicConstraints=CA:FALSE\n"
                "keyUsage=digitalSignature\nextendedKeyUsage=serverAuth\n")
    openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-days", "30",
            "-extfile", "server.ext", "-out", "leaf.pem")
    with open(f"{d}/server.pem", "w") as f:
        f.write(open(f"{d}/leaf.pem").read() + open(f"{d}/ca.pem").read())
listen = f"listen 127.0.0.1:{a.port} ssl;"
try:
    # Where localhost is ::1 first, as on macOS, every connection would otherwise begin with a refusal.
    with socket.socket(socket.AF_INET6) as s:
        s.bind(("::1", 0))
    listen += f" listen [::1]:{a.port} ssl;"
except OSError:
    pass
temp = "\n".join(f"  {k}_temp_path {d}/tmp-{k};" for k in ["client_body", "proxy", "fastcgi", "uwsgi", "scgi"])
with open(f"{d}/nginx.conf", "w") as f:
    f.write(f"""worker_processes {a.workers};
pid {d}/nginx.pid;
error_log {d}/error.log;
events {{ worker_connections 4096; }}
http {{
  access_log off;
  tcp_nodelay on;
  client_max_body_size 0;
{temp}
  upstream store {{ server {a.store}; keepalive 512; }}
  server {{
    {listen}
    ssl_certificate {d}/server.pem;
    ssl_certificate_key {d}/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_conf_command Ciphersuites TLS_AES_128_GCM_SHA256;
    keepalive_requests 1000000;
    location / {{
      proxy_pass http://store;
      proxy_http_version 1.1;
      proxy_set_header Connection "";
      proxy_set_header Host $http_host;
      proxy_buffering off;
      proxy_buffer_size 256k;
      proxy_buffers 4 256k;
      proxy_busy_buffers_size 256k;
    }}
  }}
}}
""")
pin = ["taskset", "-c", a.cpu] if shutil.which("taskset") and a.cpu else []
subprocess.run([*pin, "nginx", "-p", d, "-c", f"{d}/nginx.conf"], check=True)
print(f"https://localhost:{a.port}, trusted through {d}/ca.pem")
