# The tables of d.py with decimals as fixed-length bytes.
s=open(__import__('os').path.dirname(__import__('os').path.abspath(__file__))+'/d.py').read()
s=s.replace("k['write_page_index']=True;","k['write_page_index']=True; k['store_decimal_as_integer']=False;")
s=s.replace('lake/dec','lake/decf')
s=s.replace('/c.db','/cf.db')
exec(s)
