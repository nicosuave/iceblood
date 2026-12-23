"""Rewrites queries over Iceberg tables to read the same data files as plain Parquet, for remote.py.

usage: plain.py QUERIES BUCKETS BUCKET OUT
BUCKETS is the directory that s3sim serves. Works for the FROM lists of TPC-H and TPC-DS."""
import glob,os,re,sys
queries,buckets,bucket,out=sys.argv[1:5]
WORDS={'where','group','order','left','right','inner','full','join','on','union','limit','having','cross','intersect','except','and','as'}
os.makedirs(out,exist_ok=True)
F={}
for n in os.listdir(f'{buckets}/{bucket}'):
    found=sorted(glob.glob(f'{buckets}/{bucket}/{n}/data/**/*.parquet',recursive=True))
    if found: F[n]=['s3://'+os.path.relpath(f,buckets).replace(os.sep,'/') for f in found]
def one(m):
    name,rest,word=m.group(2).lower(),m.group(3) or '',m.group(4)
    # The table's own name stays its alias unless it has another.
    if word and word.lower() not in WORDS: name,rest=word,''
    return f'{m.group(1)}read_parquet({F[m.group(2).lower()]!r}) {name}{rest}'
names='|'.join(sorted(F,key=len,reverse=True))
for q in glob.glob(queries+'/*.sql'):
    text=re.sub(r'((?:\bfrom|\bjoin|,)\s+\(?\s*)('+names+r')\b(?!\s*\.)(?!\s*\()(\s+(?:as\s+)?(\w+))?',one,open(q).read(),flags=re.I)
    open(f'{out}/{os.path.basename(q)}','w').write(text)
