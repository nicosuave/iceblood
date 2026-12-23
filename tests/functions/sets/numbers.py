# Mathematics and bits of whole numbers.
from .common import *
def big(d=1): return R.choice(['n::bigint','m::bigint','w','(w>>30)','n::bigint*1000','12::bigint','w%100','0::bigint','7::bigint'])
def wild(d=1): return R.choice(['d','d','e','d/1000','d*1e10','1/nullif(d,0)','exp(d)','e*20','-e','n','w','2.5',"'0.25'",'1e300','-1e-300',"'inf'::double","'nan'::double",'0','1','-1','null'])
# 'x' is a double of which the last digits may differ, as DuckDB's come from the system's C library.
REALS='sin cos tan cot asin acos atan sinh cosh tanh asinh acosh atanh ln log log2 log10 exp cbrt gamma lgamma sqrt degrees radians'.split()
TEMPLATES={
 'x':[f+'({W})' for f in REALS]+['atan2({W},{W})','atan2(d,e)','log({W},{W})','log(m,d)','pow({W},{W})','d**m','{W}^({W})','(1+e)**n','-d**2','2**-m','sin({W})*cos({W})+tan(d)','exp(ln(e))'],
 'd':['even({W})','even(d)','nextafter({W},{W})','nextafter(d,e)','fmod({W},{W})','fmod(d,m)','fdiv(d,{i})','fdiv(n,m)','trunc({W})','trunc(d,{i})','trunc({W},{i})','round_even(d,{i})','round_even({W},{k})','roundbankers(n/2,0)','roundbankers(d,1)','round_even(n*0.25::double,1)','@ {W}','pi()','pi()*d','add(d,{W})','subtract({W})','subtract(d,e)','multiply(d,{W})','@ d-5','round_even(m*10+n/4,m-1)'],
 'i':['sign({W})','sign({B})','sign({C})','factorial({k})','factorial(n+20)','factorial(m*8)','m!','(m*8)!','(m+4)!','binom({k},{k})','binom(n*n,m)','binom(m*20+9,abs(n)+m*8)','binom(m*20,m*5)','gcd({B},{B})','gcd({k},{k})','greatest_common_divisor(w,m)','lcm({B}%1000,{k})','lcm(n,m)','least_common_multiple(w>>32,m*7)','{B}&{B}','{B}|{B}','xor({B},{B})','~{B}','~n+1','~(~n)','{k}<<{k}','abs(w>>40)<<m','abs(n::bigint)<<{k}','{B}>>{k}','w>>{i}','{B}>>(m*20)','bit_count({B})',
  'n::bigint&w|m','1|2&n','n+1&m*3','n&m+1','-n&3','w>>1+m','@ n','@ n-7','@ w','trunc({B})','trunc({B},{i})','trunc(w,-m*4)','round_even({B},{i})','round_even(w,-m-1)','round_even(n*5,-1)','roundbankers(w%1000,-2)','add({k},{k})','subtract(n,m)','subtract(n)','multiply(n,m)','add(n)','divide(n,{k})','divide({B},{i})','mod(n,m+1)','n%(m+1)','n%({k})','-n%3','n//(m+1)','n&null','2+3*n**0::int'],
 'c':['trunc({C})','trunc({C},1)','trunc({C},0)','trunc({C},-1)','trunc({C},-3)','trunc({C},2)','trunc({C},9)','round_even({C},1)','round_even({C},0)','round_even({C},-1)','round_even({C},-2)','round_even({C},2)','roundbankers((n*5)::decimal(9,0),-1)','roundbankers((n*0.25)::decimal(9,2),1)','@ {C}','add({C},{C})','subtract({C},1)','multiply(2.5,{C})','typeof(trunc(12.345::decimal(5,3),1))','typeof(round_even(125::decimal(5,0),-1))'],
 'o':['signbit({W})','signbit(d)'],
}
FILLS={'W':wild,'B':big}
