# make_regex_tables.py RE2: writes pkg/regex/tables.blood, Unicode's classes and cases as RE2 has them. RE2 is the directory third_party/re2/re2 of DuckDB's source.
import re,sys,os,textwrap
src=sys.argv[1]; g=open(src+'/unicode_groups.cc').read(); f=open(src+'/unicode_casefold.cc').read()
runs={}
for name,body in re.findall(r'static const URange(?:16|32) (\w+)\[\] = \{(.*?)\n\};',g,re.S): runs[name]=[(int(a),int(b)) for a,b in re.findall(r'\{\s*(\w+),\s*(\w+)\s*\}',body)]
groups=[]
for name,sign,a,na,b,nb in re.findall(r'\{\s*"(\w+)",\s*([+-]1),\s*(\w+),\s*(\d+),\s*(\w+),\s*(\d+)\s*\}',g[g.index('unicode_groups[] ='):]):
    assert sign=='+1'; r=runs.get(a,[])+runs.get(b,[]); assert len(r)==int(na)+int(nb),name; groups.append((name,r))
def pack(r):
    out=[];at=0
    for lo,hi in r: out.append(f'{lo-at:x}'+(f'+{hi-lo:x}' if hi>lo else '')); at=hi+1
    return ' '.join(out)
folds=re.findall(r'\{ (\d+), (\d+), (-?\w+) \}',f[f.index('unicode_casefold[]'):f.index('num_unicode_casefold')])
CODE={'EvenOdd':(1,0),'OddEven':(2,0),'EvenOddSkip':(3,0),'OddEvenSkip':(4,0)}
def fold(d): return CODE.get(d) or (0,int(d))
out=['/// Classes and cases of characters, as RE2 has them in unicode_groups.cc and unicode_casefold.cc. Written by','/// tests/functions/make_regex_tables.py.','namespace regex','',
 "/// Names of classes and their runs in order. A run is how far it starts from the end of the one before, then how many more","/// characters it has, in hexadecimal.",f'priv const CLASSES: [(str, str); {len(groups)}] = [']
out+=[f'    ("{n}", "{pack(r)}"),' for n,r in sorted(groups)]+[']','',
 '/// Characters with another case: first, last, how the other one is found, and for way 0 what to add. Ways 1 and 2 swap an even','/// number with the next, and an odd one. Ways 3 and 4 do so for every other character only.',f'priv const FOLDS: [(u32, u32, u8, i32); {len(folds)}] = [']
items=[f'({int(a):#x}, {int(b):#x}, {fold(d)[0]}, {fold(d)[1]}),' for a,b,d in folds]
out+=textwrap.wrap(' '.join(i.replace(' ','~') for i in items),150,initial_indent='    ',subsequent_indent='    ')
text='\n'.join(out+[']',''])
text=text[:text.index('priv const FOLDS')]+text[text.index('priv const FOLDS'):].replace('~',' ')
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','..','pkg','regex','tables.blood'),'w').write(text)
print(len(groups),'classes',len(folds),'cases',len(text),'bytes')
