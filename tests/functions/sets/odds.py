# Hashes, formats, accents, paths and sizes.
from .common import *
# FORMAT and PRINTF with every flag, mostly ones that go with the value.

VALUES={'i':['n','m','w','-5','0','123456789','null::int',"2147483648"],'r':['d','e','0.5','-1234567.891','1e15','1e-7','0.1','5e-324','2e-20*d',"'inf'::double","'-inf'::double","'nan'::double",'d*1e9','100.0::double','2.5','d::decimal(12,3)'],'t':['s','t','l',"'abc'","'日本é'","''",'day','ts','u','null::varchar'],'o':['ok','true','false']}
def spec(k,c):
    r=lambda p,xs: R.choice(xs) if R.random()<p else ''
    ty=r(.6,{'i':'dxXobBnc'if not c else 'dxXoic','r':'eEfFgGaA','t':'s','o':'ds'}[k] if R.random()<.93 else 'dxfsgepcAq')
    width=r(.5,['1','5','12','20']); pr=('.'+R.choice(['0','1','3','10','17','25','60','']) if R.random()<(.5 if k=='r' else .15) else '')
    if c: return ''.join(r(.15,[f]) for f in '-+ #0')+width+pr+r(.1,['l','ll','h'])+(ty or {'i':'d','r':'f','t':'s','o':'d'}[k])
    return r(.35,['<','>','^','*<','x>','.^','é^','=','*='])+(r(.25,['+','-',' ']) if k!='t' or R.random()<.1 else '')+(r(.15,['#']) if k!='t' else '')+(r(.2,['0']) if k!='t' else '')+width+(r(.15,[',','_',"'",'t']) if k in 'ir' else '')+pr+r(.03,['n'])+ty
def written(c):
    ks=[R.choice('iirrrtto') for _ in range(R.randrange(1,4))]; args=[R.choice(VALUES[k]) for k in ks]; out=''
    at=R.random()<.15
    for j in (R.sample(range(len(ks)),len(ks)) if at else range(len(ks))):
        z=spec(ks[j],c); z=z.replace('#','') if re.search(r'\.(0|\D|$)',z) else z; out+=R.choice(['','|',' a ','é']+(['%%'] if c else ['{{','}}']))
        out+=('%'+(f'{j+1}$' if at else '')+z) if c else '{'+(str(j) if at else '')+(':'+z if z or R.random()<.1 else '')+'}'
    if R.random()<.03: out+=R.choice(['{','}','{9}','%','%5'])
    return ('printf(' if c else 'format(')+q(out)+','+','.join(args)+')'
MARKS=['\u0301','\u0323','\u0300','\u0308','\u0327','\u0302','\u0345','\u0338','\u3099','\u0315','\u05b0','\u1dce']
def accents(d=1): return q(''.join(R.choice(['a','e','E','o','U','ß','é','ü','Å','ậ','ø','한','각','ᄒ','ᅡ','ᆫ','が','は','ﬁ','²','Ω','\u212b','\u1e69','日',' ','ﾞ','क़','\U0001d15e','ẛ','ǖ']+MARKS*2) for _ in range(R.randrange(0,9)))) if R.random()<.8 else R.choice(['s','t','u','l'])
def size(d=1): return q(R.choice(['','',' ','-'])+R.choice(['1','16','1.5','0.001','1e3','12.345','7','123456789','.5','','x'])+R.choice(['',' ','  '])+R.choice(['','B','b','KB','kb','k','MB','m','GB','g','TB','t','KiB','MiB','gib','TiB','PB','bytes','byte','kilobytes','q',' KB '])) if R.random()<.95 else 'null'
def bits(d=1): return R.choice(['s','t','l','b','encode(s)','d','e','n::bigint','w','abs(n)','m','day','ts','tod','ok','tz','n is null','d::decimal(9,3)','d::decimal(18,2)','d::decimal(30,5)','1','-1','2.5',"'a'",'null','md5(s)::uuid','true','5000000000',"date '1950-02-03'"])
def piece(d=1): return R.choice(['s','t',"'a'","'b/c'","'/x'","'..'","'../y'","'.'","''","'a/'","'//z'","'s3://b/k'","'file:/q'","'C:\\d'","'\\\\h\\s'","'a/../../b'","'http://h'","'x:'","'/'","null"])
TEMPLATES={
 't':['format(\'{:.0f} {:.1f}\',n/2,m/4)','printf(\'%.0f %.2f\',n/2,m/8)','{G}']*14+['{Q}']*14+['strip_accents({A})','nfc_normalize({A})','strip_accents(s||t)','nfc_normalize({A}||{A})','path_join({J},{J})','path_join({J},{J},{J})','path_join({J})','switch({k},map {1:\'a\',2:\'é\',3:{q}})','switch({k},map {1:\'ab\',2:\'b\'},{t})','switch(map {true:\'x\',false:\'y\'})','switch(s,map {{q}:1,\'41\':2})::varchar','case when n>1000 then error(\'x\') else s end','assert_true(id>=0)::varchar','assert_true(n>1000,s)::varchar'],
 'i':['hash({H})','hash({H})','hash({H},{H})','hash({H},{H},{H})','hash(s,n::bigint,d)','parse_formatted_bytes({Y})','parse_formatted_bytes({Y})','md5_number_lower({t})','md5_number_upper({t})','md5_number_lower({b})','uuid_extract_version(md5({t})::uuid)','hash(s)%16','hash(id)&7'],
 'w':['error(s)','uuid_extract_timestamp((\'018f8e1a-\'||lpad(abs(n)::varchar,4,\'0\')||\'-7000-8000-123456789abc\')::uuid)','uuid_extract_timestamp(md5(s)::uuid)','uuid_extract_timestamp(\'ffffffff-ffff-7000-8000-123456789abc\')'],
 'l':['equi_width_bins({E},{E},{N},{O})','equi_width_bins({E},{E},{N},{O})','equi_width_bins({K},{K},{N},{O})','equi_width_bins({K},{K},{N},{O})'],
}
FILLS={'G':lambda:written(False),'Q':lambda:written(True),'A':accents,'Y':size,'H':bits,'J':piece,'q':lambda:q(R.choice(WORDS)),'E':lambda:R.choice(['0.0','1.0','0.5','-3.7','123.456','1e6','1e-9','2','-1e300','1e300','1.0','99.9','12345.678']),'K':lambda:str(R.choice([0,1,10,-7,100,1234,99999,5000000000,-123456789,4611686018427387904,17,-4611686018427387904])),'N':lambda:R.choice(['1','2','3','5','10','7','100','0']),'O':lambda:R.choice(['true','false'])}
