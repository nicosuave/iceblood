# make_tables.py [ROWS]: makes the table that compare.py and list.py read, as an Iceberg table and as f.parquet.
import random,os,shutil,sys,tempfile,pyarrow as pa,pyarrow.parquet as pq,datetime as D
from pyiceberg.catalog.sql import SqlCatalog
R=random.Random(11); A=list('aabbcAZ012 ,,//..\\%+-_=?*(')+['é','ü','ß','日','😀','e\u0301','👨‍👩‍👧','🇩🇪','🇫🇷','각','\u00a0','\u2003','\n','\r\n',"'",'क्षि']
def word(k=8): return ''.join(R.choice(A if R.random()<.5 else 'abcab ,') for _ in range(R.randrange(0,k)))
N=int(sys.argv[1]) if len(sys.argv)>1 else 300
def nul(f): return [None if R.random()<.08 else f() for _ in range(N)]
def ts():
    r=R.choice([1,1000,10**6,3600*10**6]); return D.datetime(1970,1,1)+D.timedelta(microseconds=R.randrange(-3*10**15,6*10**15)//r*r)
S=pa.schema([('id',pa.int64()),('s',pa.string()),('t',pa.string()),('u',pa.string()),('l',pa.string()),('n',pa.int32()),('m',pa.int32()),('w',pa.int64()),('d',pa.float64()),('e',pa.float64()),('b',pa.binary()),('day',pa.date32()),('ts',pa.timestamp('us')),('ts2',pa.timestamp('us')),('day2',pa.date32()),('tz',pa.timestamp('us','UTC')),('tod',pa.time64('us')),('ok',pa.bool_())])
cols={'id':list(range(N)),'s':nul(word),'t':nul(lambda:word(4)),'u':nul(lambda:R.choice([',','a','b','ab','','/','é','.',' '])),'l':nul(lambda:word(40)+R.choice(['','x'*70])),
 'n':nul(lambda:R.randrange(-4,9)),'m':nul(lambda:R.randrange(0,5)),'w':nul(lambda:R.choice([R.randrange(-2**63,2**63),R.randrange(-10**6,10**6),R.randrange(0,300),2**63-1,-2**63,0])),
 'd':nul(lambda:R.choice([R.uniform(-3,3),R.uniform(-1e6,1e6),R.randrange(-5,6)*1.0,R.randrange(-50,60)/10,0.0,1.0])),'e':nul(lambda:R.uniform(0,1)),
 'b':nul(lambda:bytes(R.choice([97,98,0xff,0xc3,0xa9,0xe2,0x82,0xac,0,32,0xf0,0x9f,0x98,0x80]) for _ in range(R.randrange(0,7)))),
 'day':nul(lambda:D.date(1970,1,1)+D.timedelta(days=R.randrange(-40000,60000))),'ts':nul(ts),'ts2':nul(ts),'day2':nul(lambda:D.date(1970,1,1)+D.timedelta(days=R.randrange(-800,900))),'tz':nul(lambda:ts().replace(tzinfo=D.timezone.utc)),'tod':nul(lambda:D.time(R.randrange(24),R.randrange(60),R.randrange(60),R.choice([0,R.randrange(10**6)]))),'ok':nul(lambda:R.random()<.5)}
w=os.path.join(tempfile.gettempdir(),'iceblood-functions')+'/lake'; shutil.rmtree(w,ignore_errors=True); os.makedirs(w)
a=pa.table(cols,schema=S); pq.write_table(a,f'{w}/f.parquet')
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
ice=cat.create_table('m.f',S,location=f'file://{w}/f'); ice.append(a)
md=ice.metadata_location.replace('file://',''); shutil.copy(md,f'{w}/f/metadata/v1.metadata.json'); open(f'{w}/f/metadata/version-hint.text','w').write('1')
