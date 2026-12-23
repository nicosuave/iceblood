# cmp.py DIR: compares the answers that run.sh left there. Rows are compared in order.
import glob,csv,sys
def norm(c):
    try: return repr(round(float(c),6))
    except: return c
bad=0;n=0
for i in sorted(glob.glob(sys.argv[1]+'/*.i')):
    a=[[norm(c) for c in r] for r in csv.reader(open(i))][1:]
    d=[r for r in csv.reader(open(i[:-1]+'d'))]
    b=[[norm(c) for c in r] for r in d[len(d)-len(a):]] if a else []
    n+=1
    if a!=b: bad+=1; print('DIFF',i,a[:3],b[:3], open(i[:-1]+'err').read()[-300:])
    # Before its rows DuckDB prints "true" for the secret.
    if not a and d and not d[-1][-1].endswith('true'): bad+=1; print('EMPTY BUT DUCK HAS',i,d[-1:],open(i[:-1]+'err').read()[-200:])
print(n,'compared',bad,'differ')
sys.exit(bad>0)
