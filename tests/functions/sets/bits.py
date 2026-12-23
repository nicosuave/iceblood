# BIT values.
from .common import *
def bitty(d=1):
    r=R.random()
    if r<.35: return "(repeat('10',abs(n)::int%5)||bin(id))::bit"
    if r<.6: return R.choice(['n::bigint::bit','id::bigint::bit','m::bigint::bit','d::double::bit','ok::bit'])
    if r<.75: return R.choice(["(s||'a')::blob::bit","nullif(b,''::blob)::bit","encode(u||'é')::bit"])
    if r<.8: return 'null::bit'
    return q(''.join(R.choice('01') for _ in range(R.choice([1,2,3,8,9,17,64]))))+'::bit'
def even(d=1): return R.choice(["bin(id+1024)::bit","bin(abs(n)%1000+1024)::bit","bin(abs(m)+1024)::bit","'10110011101'::bit","null::bit"])
TEMPLATES={
 'w':['{1} & {1}','{1} | {1}','xor({1},{1})','{0} & {0}','~{0}','{0} << abs(m)','{0} << {k}','{0} >> {k}','bitstring({0},{k}+20)','bitstring(bin(id),{k}+8)','bitstring({t},8)','set_bit({0},{k},{k})','set_bit({0},0,abs(m)%2)','{0}','({0})::blob::bit',
  'coalesce({0},{0})','greatest({1},{1})','{t}::bit','bin(id)::bit::blob::varchar','case when {0}<{0} then {0} end','({1})::varchar::bit','bit_or({1}) over (partition by m)','bit_and({1}) over (partition by m)','bit_xor({1}) over (partition by m)','bitstring_agg(id,0,600) over (partition by m)','min({0}) over (partition by m)','max({0}) over (partition by m)'],
 't':['({0})::varchar','{0}||{0}','{0}||s'],
 'i':['hash({0})','bit_count({0})','bit_length({0})','length({0})','octet_length({0})','len({0})','bit_position({0},{0})',"bit_position('01'::bit,{0})","bit_position('1'::bit,{0})",'get_bit({0},{k})','get_bit({0},0)','({0})::bigint','(id::bigint::bit)::bigint'],
 'o':['{0}={0}','{0}<{0}','{0}>={1}','{0} is distinct from {0}','right(bin(id),8)::bit::bool',"{0} in ('1'::bit,'101'::bit)"],
}
FILLS={'0':bitty,'1':even}
