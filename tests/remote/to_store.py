"""to_store.py SRC DST URL: copies a lake of Iceberg tables made on local disk into a bucket directory of s3sim, with every path in
its metadata, manifest lists and manifests rewritten to URL. Data files are hard-linked. Serving a local lake as it is reads the
data files from disk, so that timings over the store leave the network out. Needs fastavro. Position delete files, which hold paths
too, are refused, unlike deletion vectors.
    python3 to_store.py $PWD/lake/ds10 $PWD/s3/lake/ds10 s3://lake/ds10"""
import fastavro, glob, json, os, sys

src, dst, url = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3].rstrip('/')


def moved(x):
    if isinstance(x, str): return x.replace('file://' + src + '/', url + '/').replace(src + '/', url + '/')
    if isinstance(x, dict): return {k: moved(v) for k, v in x.items()}
    if isinstance(x, list): return [moved(v) for v in x]
    return x


def copy_avro(a, b, sizes):
    with open(a, 'rb') as f:
        r = fastavro.reader(f)
        rows, schema = [moved(x) for x in r], r.writer_schema
        meta = {k: v for k, v in r.metadata.items() if not k.startswith('avro.')}
    for x in rows:
        if x.get('data_file', {}).get('content') == 1 and x['data_file']['file_format'].lower() != 'puffin': sys.exit(f'{a}: position deletes')
        if 'manifest_length' in x: x['manifest_length'] = sizes[os.path.basename(x['manifest_path'])]
    with open(b, 'wb') as f: fastavro.writer(f, schema, rows, metadata=meta, codec='deflate')
    sizes[os.path.basename(b)] = os.path.getsize(b)


os.makedirs(dst)
for t in sorted(os.listdir(src)):
    if not os.path.isdir(f'{src}/{t}/metadata'): continue
    os.makedirs(f'{dst}/{t}/metadata')
    for p in glob.glob(f'{src}/{t}/data/**/*.*', recursive=True):
        os.makedirs(os.path.dirname(dst + p[len(src):]), exist_ok=True)
        os.link(p, dst + p[len(src):])
    sizes = {}
    # Manifest lists hold the sizes of the manifests, so they come last.
    for p in sorted(glob.glob(f'{src}/{t}/metadata/*.avro'), key=lambda p: os.path.basename(p).startswith('snap-')): copy_avro(p, dst + p[len(src):], sizes)
    with open(f'{src}/{t}/metadata/version-hint.text') as f: version = f.read().strip()
    with open(f'{src}/{t}/metadata/v{version}.metadata.json') as f, open(f'{dst}/{t}/metadata/v1.metadata.json', 'w') as g: json.dump(moved(json.load(f)), g)
    with open(f'{dst}/{t}/metadata/version-hint.text', 'w') as f: f.write('1')
    print(t, flush=True)
