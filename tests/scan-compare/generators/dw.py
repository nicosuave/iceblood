# The tables of d.py with two more columns, one of 38 digits.
s=open(__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/d.py').read()
s=s.replace("pa.table({'id'","pa.table({'w':dec(np.sort(rng.integers(-10**15,10**15,N)),38,4,none) if k<2 else pa.array([Decimal(int(x)*10**12).scaleb(-4) for x in rng.integers(-10**15,10**15,N)],pa.decimal128(38,4)),'q':dec(np.arange(N)//40000*100,12,2,none),'id'")
s=s.replace('lake/dec','lake/decw')
s=s.replace('/c.db','/cw.db')
exec(s)
