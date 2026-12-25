"""Trino with one catalog, `l`, over an Iceberg REST catalog: fetched once with the Java that it wants, started by `Trino(uri)`.
For the other scripts here."""
import atexit, base64, datetime, decimal, hashlib, io, json, os, shutil, socket, subprocess, sys, tarfile, tempfile, time, urllib.request, zipfile
import pyarrow as pa
VERSION = '484'; URL = f'https://github.com/trinodb/trino/releases/download/{VERSION}/trino-server-{VERSION}.tar.gz'
# Trino wants Java 25. This one is the build of conda-forge, which has no version of its own for headless machines but runs on them.
JAVA = ('https://conda.anaconda.org/conda-forge/linux-64/openjdk-25.0.5.1-h2f8d1b8_26.conda', '7ce555b65f5145b5f5377f8c822c9afb4a11d587cb7f4ceb2ddab05902b5645f')


def home():
    d = os.path.join(os.environ.get('ICEBLOOD_TESTS', os.path.join(tempfile.gettempdir(), 'iceblood-tests')), 'trino'); os.makedirs(d, exist_ok=True)
    if not os.path.exists(d + '/jdk25'):
        b = urllib.request.urlopen(JAVA[0]).read()
        if hashlib.sha256(b).hexdigest() != JAVA[1]: sys.exit('the Java that came is not the one expected')
        z = zipfile.ZipFile(io.BytesIO(b)); raw = pa.CompressedInputStream(pa.py_buffer(z.read(next(n for n in z.namelist() if n.startswith('pkg-')))), 'zstd').read()
        tarfile.open(fileobj=io.BytesIO(raw)).extractall(d + '/jdk25.new', filter='tar'); os.rename(d + '/jdk25.new', d + '/jdk25')
    if not os.path.exists(f'{d}/trino-server-{VERSION}'):
        t = tempfile.mkdtemp(dir=d); urllib.request.urlretrieve(URL, t + '/a.tgz'); tarfile.open(t + '/a.tgz').extractall(t, filter='tar'); p = f'{t}/trino-server-{VERSION}/plugin'
        # The archive links the same file into many plugins, so all of it is unpacked first.
        for x in os.listdir(p):
            if x != 'iceberg': shutil.rmtree(f'{p}/{x}')
        os.rename(f'{t}/trino-server-{VERSION}', f'{d}/trino-server-{VERSION}'); shutil.rmtree(t)
    return d


class Trino:
    def __init__(s, uri, props={}):
        d = home(); s.W = tempfile.mkdtemp(prefix='trino-'); c = s.W + '/etc'; os.makedirs(c + '/catalog')
        with socket.socket() as k: k.bind(('127.0.0.1', 0)); port = k.getsockname()[1]
        s.uri = f'http://127.0.0.1:{port}'; put = lambda n, t: open(f'{c}/{n}', 'w').write(t)
        put('node.properties', f'node.environment=test\nnode.id=one\nnode.data-dir={s.W}/data\n')
        put('config.properties', f'coordinator=true\nnode-scheduler.include-coordinator=true\nhttp-server.http.port={port}\ndiscovery.uri={s.uri}\nquery.max-memory-per-node=512MB\nweb-ui.enabled=false\ncatalog.management=static\n')
        put('log.properties', 'io.trino=WARN\nio.airlift=WARN\n')
        put('catalog/l.properties', '\n'.join(f'{k}={v}' for k, v in {'connector.name': 'iceberg', 'iceberg.catalog.type': 'rest', 'iceberg.rest-catalog.uri': uri, 'fs.hadoop.enabled': 'true', 'iceberg.register-table-procedure.enabled': 'true', 'iceberg.metadata-cache.enabled': 'false', **props}.items()) + '\n')
        java = d + '/jdk25/lib/jvm/bin/java'; root = f'{d}/trino-server-{VERSION}'; env = {k: v for k, v in os.environ.items() if k not in ('JAVA_TOOL_OPTIONS', '_JAVA_OPTIONS')}
        s.log = open(s.W + '/log', 'w')
        s.server = subprocess.Popen([java, '-Xmx2G', '-XX:+ExitOnOutOfMemoryError', '--add-modules=jdk.incubator.vector', '--sun-misc-unsafe-memory-access=allow', '-Djdk.attach.allowAttachSelf=true', '--enable-native-access=ALL-UNNAMED', f'-Dconfig={c}/config.properties', f'-Dnode.data-dir={s.W}/data',
                                     f'-Dnode.id=one', '-Dnode.environment=test', f'-Dlog.levels-file={c}/log.properties', '-cp', root + '/lib/*', 'io.trino.server.TrinoServer'], cwd=s.W, env=env, stdout=s.log, stderr=s.log)
        os.path.exists(s.W + '/plugin') or os.symlink(root + '/plugin', s.W + '/plugin'); atexit.register(s.stop)
        for _ in range(600):
            try:
                if not json.load(urllib.request.urlopen(s.uri + '/v1/info'))['starting']: s.run('select 1'); return
            except (OSError, RuntimeError): pass
            if s.server.poll() is not None: break
            time.sleep(.2)
        sys.exit('Trino did not start, see ' + s.W + '/log')

    def stop(s): s.server.kill(); s.server.wait(); shutil.rmtree(s.W, ignore_errors=True)

    def run(s, q):
        """The rows, as JSON has them. Real numbers stay texts where JSON has none, and decimals and moments always are."""
        r = urllib.request.Request(s.uri + '/v1/statement', q.encode(), {'X-Trino-User': 'test', 'X-Trino-Catalog': 'l', 'X-Trino-Schema': 'd', 'X-Trino-Time-Zone': 'UTC', 'X-Trino-Client-Capabilities': 'PARAMETRIC_DATETIME'}); out = []
        while True:
            a = json.load(urllib.request.urlopen(r)); out += a.get('data') or []
            if 'error' in a:
                # What Trino says first is often only where it was, so the innermost cause comes first here.
                e = a['error']; c = e.get('failureInfo') or {}
                while c.get('cause'): c = c['cause']
                raise RuntimeError(f"{e['errorName']}: {c.get('message') or ''}: {e['message']}")
            if 'nextUri' not in a: return [tuple(x) for x in out]
            r = a['nextUri']

    def arrow(s, table, schema):
        """All rows of `table` in the types of `schema`, whose fields are the table's."""
        rows = s.run(f"select {', '.join(chr(34) + f.name + chr(34) for f in schema)} from {table}")
        return pa.table([pa.array([value(r[i], f.type) for r in rows], f.type) for i, f in enumerate(schema)], schema=schema)


def value(v, t):
    if v is None: return None
    if pa.types.is_struct(t): return {t.field(i).name: value(x, t.field(i).type) for i, x in enumerate(v)}
    if pa.types.is_list(t): return [value(x, t.value_type) for x in v]
    if pa.types.is_map(t): return [(value(k, t.key_type), value(x, t.item_type)) for k, x in v.items()]
    if pa.types.is_floating(t): return float(v)
    if pa.types.is_decimal(t): return decimal.Decimal(v)
    if pa.types.is_date(t): return datetime.date.fromisoformat(v)
    if pa.types.is_time(t): return datetime.time.fromisoformat(v)
    if pa.types.is_timestamp(t): return datetime.datetime.fromisoformat(v.replace(' UTC', '+00:00'))
    if pa.types.is_binary(t) or pa.types.is_large_binary(t): return base64.b64decode(v)
    if isinstance(t, pa.UuidType): return __import__('uuid').UUID(v).bytes
    return v
