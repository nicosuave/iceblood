# accent_tables.py: writes pkg/exec/accents_table.blood: which characters go on top of others, what each is made of and what pairs become. Needs a Python with Unicode 15.1 (3.13), the version of the utf8proc in DuckDB 2.0.1.
import os,unicodedata as u
assert u.unidata_version=='15.1.0',u.unidata_version
cs=[c for c in range(0x80,0x110000) if not 0xd800<=c<0xe000]
runs=[]
for c in cs:
    k=u.combining(chr(c))+(256 if u.category(chr(c))[0]=='M' else 0)
    if not k: continue
    if runs and runs[-1][1]==c-1 and runs[-1][2]==k: runs[-1][1]=c
    else: runs.append([c,c,k])
parts=[]; pairs=[]
for c in cs:
    d=u.decomposition(chr(c))
    if not d or d[0]=='<': continue
    d=[int(x,16) for x in d.split()]; parts.append((c,d[0],d[1] if len(d)>1 else 0))
    if len(d)==2 and u.normalize('NFC',chr(c))==chr(c): pairs.append((d[0],d[1],c))
def table(name,doc,t,rows,n):
    s=f'/// {doc}\npriv const {name}: [{t}; {len(rows)}] = [\n'
    for i in range(0,len(rows),n): s+='    '+', '.join(rows[i:i+n])+',\n'
    return s+']\n'
f=lambda x:'('+', '.join(hex(v) for v in x)+')'
o='/// Written by tests/functions/accent_tables.py from Unicode 15.1.\nnamespace exec\n\n'
o+=table('ON_TOP','Runs of characters: first, last, and their combining class, plus 256 if they are marks, such as accents.','(u32, u32, u16)',[f'({a:#x}, {b:#x}, {k})' for a,b,k in runs],6)+'\n'
o+=table('MADE_OF','Characters and the one or two others that each is made of.','(u32, u32, u32)',[f(x) for x in parts],6)+'\n'
o+=table('BECOME','Pairs of characters and the one that they become.','(u32, u32, u32)',[f(x) for x in sorted(pairs)],6)
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'../../pkg/exec/accents_table.blood'),'w').write(o)
