# real_tables.py: writes pkg/reals/tables.blood, the constants that pkg/reals works with, each as two doubles, and cases_tests.blood, true answers to test it with. Needs mpmath.
import os,struct
from mpmath import mp,mpf,pi,sin,atan,log,floor
mp.prec=1400
def bits(x): return struct.unpack('<Q',struct.pack('<d',float(x)))[0]
def rnd(x):
    old=mp.prec; mp.prec=53; y=+x; mp.prec=old; return y
def two(x):
    h=rnd(x); return bits(h),bits(rnd(x-h))
def head(x,n):  # the first n bits of x
    from mpmath import frexp,ldexp
    m,e=frexp(x); return ldexp(floor(ldexp(m,n)),e-n)
def table(name,doc,xs):
    w=[b for x in xs for b in two(x)]
    s=f'/// {doc}\npriv const {name}: [u64; {len(w)}] = [\n'
    for i in range(0,len(w),4): s+='    '+', '.join(f'0x{b:016x}' for b in w[i:i+4])+',\n'
    return s+']\n\n'
def one(name,x): return f'priv const {name}: f64 = std.f64.from_bits(0x{bits(x):016x})\n'
o='/// Written by tests/functions/real_tables.py. In the tables each number is a double and what it lacks.\nnamespace reals\n\n'
o+=table('POWERS','2^(i/128).',[mpf(2)**(mpf(i)/128) for i in range(128)])
o+=table('SINES','sin(i * pi/256), up to pi/2.',[sin(pi*i/256) for i in range(129)])
o+=table('ARCS','atan(i/128).',[atan(mpf(i)/128) for i in range(129)])
# For x in [0.707, 1.414): i = nearest(128 x) - 90, 1/x to 9 bits, and what its logarithm takes away.
inv=[mpf(1) if i==128 else mpf(int(floor(mpf(512)*128/i+mpf(1)/2)))/512 for i in range(90,183)]
o+='/// 1/x in nine bits for x = i/128, from 90 on.\npriv const INVERSES: [f64; %d] = [\n'%len(inv)
for i in range(0,len(inv),8): o+='    '+', '.join(repr(float(x)) for x in inv[i:i+8])+',\n'
o+=']\n\n'+table('LOGS','-ln of those.',[-log(x) for x in inv])
# 2/pi in words of 32 bits after the point.
v=2/pi; ws=[]
for _ in range(40): v*=2**32; w=int(floor(v)); ws.append(w); v-=w
o+='/// The bits of 2/pi after the point.\npriv const TWO_OVER_PI: [u64; 40] = [\n'
for i in range(0,40,8): o+='    '+', '.join(f'0x{w:08x}' for w in ws[i:i+8])+',\n'
o+=']\n\n'
def parts(name,x,n):
    a=head(x,n); b=rnd(x-a); return one(name+'_1',a)+one(name+'_2',b)+one(name+'_3',rnd(x-a-b))
o+=parts('STEP',pi/256,24)+parts('OCTAVE',log(2)/128,32)
for n,x in [('LN2',log(2)),('PI',pi),('LOG2_E',1/log(2)),('LOG10_E',1/log(10)),('HALF_LN_TAU',log(2*pi)/2),('EULER',mp.euler)]:
    h,l=two(x); o+=f'priv const {n}: Two = Two {{ hi: std.f64.from_bits(0x{h:016x}), lo: std.f64.from_bits(0x{l:016x}) }}\n'
from mpmath import bernoulli,zeta
o+='\n/// What Stirling\'s series adds to ln(gamma(x)): the factors of 1/x, 1/x^3 and so on.\npriv const STIRLING: [f64; 12] = ['+', '.join(repr(float(bernoulli(2*k)/(2*k*(2*k-1)))) for k in range(1,13))+']\n\n'
o+='/// zeta(k)/k with alternating signs from k = 2: the series of ln(gamma(1 + x)).\npriv const ZETAS: [f64; 26] = ['+', '.join(repr(float((-1)**k*zeta(k)/k)) for k in range(2,28))+']\n'
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','..','pkg','reals','tables.blood'),'w').write(o)
import random
mp.prec=200; R=random.Random(3)
from mpmath import cos,tan,asin,acos,sinh,cosh,tanh,exp,cbrt,asinh,acosh,atanh,gamma,sign,log10
F=[(sin,'w'),(cos,'w'),(tan,'w'),(asin,'u'),(acos,'u'),(atan,'w'),(sinh,'h'),(cosh,'h'),(tanh,'t'),(exp,'h'),(log,'p'),(lambda x:log(x)/log(2),'p'),(log10,'p'),(lambda x:sign(x)*cbrt(abs(x)),'w'),(asinh,'w'),(lambda x:acosh(x),'o'),(atanh,'u'),(gamma,'g'),(lambda x:x**mpf(2.7),'p'),(lambda x:mpf(2.7)**x,'h')]
D={'w':lambda:R.choice([R.uniform(-5,5),R.uniform(-1e5,1e5),R.uniform(-1,1)*10**R.uniform(-8,15)]),'u':lambda:R.uniform(-1,1),'h':lambda:R.choice([R.uniform(-2,2),R.uniform(-600,600)]),'t':lambda:R.uniform(-5,5),
 'p':lambda:R.choice([R.uniform(0,3),10**R.uniform(-100,100)]),'o':lambda:1+10**R.uniform(-5,6),'g':lambda:R.choice([R.uniform(0,5),R.uniform(0,170),R.uniform(-20,0)])}
o='/// Written by tests/functions/real_tables.py: the number of a function, what it is given and the nearest double to its answer.\nnamespace reals\n\n'
c=[(i,bits(x),bits(f(mpf(x)))) for i,(f,d) in enumerate(F) for x in [D[d]() for _ in range(20)]]
o+=f'priv const CASES: [(u64, u64, u64); {len(c)}] = [\n'+''.join(f'    ({i}, 0x{x:016x}, 0x{y:016x}),\n' for i,x,y in c)+']\n'
open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','..','pkg','reals','cases_tests.blood'),'w').write(o)
