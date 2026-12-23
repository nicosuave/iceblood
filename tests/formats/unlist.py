# Turns tables of format version 1 into the oldest kind, whose metadata names its manifests itself. Iceberg
# no longer writes these. Usage: unlist.py TABLE_DIR...
import fastavro,glob,json,os,sys
here=lambda u:u.replace('s3:/',os.environ.get('S3ROOT',''))
for d in sys.argv[1:]:
    gone=set()
    for p in glob.glob(d+'/metadata/v*.metadata.json'):
        m=json.load(open(p)); assert m['format-version']==1
        for s in m.get('snapshots',[]):
            if 'manifest-list' in s:
                l=s.pop('manifest-list'); s['manifests']=[r['manifest_path'] for r in fastavro.reader(open(here(l),'rb'))]; gone.add(l)
        json.dump(m,open(p,'w'))
    for l in gone: os.remove(here(l))
    print(d,len(gone))
