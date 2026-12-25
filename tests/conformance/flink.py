"""Flink with the catalog `l` over an Iceberg REST catalog. Its jars come from Maven once. For the other scripts here."""
import atexit, os, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))


def jars():
    d = os.path.join(os.environ.get('ICEBLOOD_TESTS', os.path.join(tempfile.gettempdir(), 'iceblood-tests')), 'flink')
    if not os.path.exists(d + '/done'):
        os.makedirs(d, exist_ok=True); subprocess.run(['mvn', '-q', '-f', HERE + '/flink-pom.xml', 'dependency:copy-dependencies', f'-DoutputDirectory={d}/jars'], check=True); open(d + '/done', 'w').close()
    return d + '/jars'


class Flink:
    def __init__(s, uri):
        opens = [f'--add-opens=java.base/{m}=ALL-UNNAMED' for m in ('java.lang', 'java.lang.invoke', 'java.nio', 'java.util', 'java.util.concurrent', 'java.util.concurrent.atomic', 'java.time', 'java.math', 'java.net', 'java.io', 'java.text')]
        s.p = subprocess.Popen(['java', '-Xmx1500m', '-cp', jars() + '/*', *opens, HERE + '/Flink.java'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8'); atexit.register(s.p.kill)
        s.run(f"create catalog l with ('type'='iceberg', 'catalog-type'='rest', 'uri'='{uri}', 'cache-enabled'='false')")

    def run(s, q):
        s.p.stdin.write(q + '\n.\n'); s.p.stdin.flush()
        while True:
            l = s.p.stdout.readline()
            if l == 'ok\n': return
            if l.startswith('failed: ') or not l: raise RuntimeError(l[-900:] or 'Flink ended')

    def changes(s, table, rows):
        """Sends rows ('+I', 'values in SQL') as one changelog."""
        s.run(f'changes {table}\n' + '\n'.join(f'{k}|{v}' for k, v in rows))
