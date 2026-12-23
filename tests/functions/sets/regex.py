# Regular expressions.
from .common import *
ATOMS=['a','b','c','x','é','日',',','/',' ','.','.','\\d','\\w','\\s','\\W','\\D','[a-c]','[^a]','[^,/]','[[:alpha:]]','[[:^digit:]]','\\pL','\\p{Greek}','\\PL','[é-日]','[\\d,]','\\.','\\/','\\x61','\\x{e9}','ab','abc','[a-cx-z0-9]','(?:)','\\pM','[^\\pL\\d]']
EDGES=['^','$','\\b','\\B','\\A','\\z']
def pattern(d=3):
    r=R.random()
    if d==0 or r<.35: return R.choice(ATOMS) if R.random()<.9 else R.choice(EDGES)
    if r<.6: return pattern(d-1)+pattern(d-1)
    if r<.72: return '('+pattern(d-1)+')'
    if r<.80: return '('+pattern(d-1)+'|'+pattern(d-1)+')'
    if r<.83: return '(?'+R.choice(['i','s','m','U','is','-s','i-m'])+R.choice([':',')'] )+pattern(d-1)
    if r<.85: return '(?P<g'+str(R.randrange(9))+'>'+pattern(d-1)+')'
    q=R.choice(['*','+','?','*','+','?','{2}','{1,2}','{0,1}','{2,}','{0}'])+R.choice(['','','?'])
    x=pattern(d-1)
    return (x if len(x)==1 or x[0]=='[' and x[-1]==']' else R.choice(['(','(?:'])+x+')')+q
def reg():
    r=R.random()
    if r<.03: return R.choice(['u','t'])
    if r<.05: return 'null'
    if r<.08: return q(R.choice(['(','[','a**','+a','\\8','a{3,2}','(?z)a','[b-a]','a)','(?<x','\\']))
    if r<.2: return q(R.choice(['^','','(?i)','.*'])+R.choice(['ab','a','é','/a','a.b','a\\.b','x_y','%'])+R.choice(['$','','.*','']))
    p=pattern()
    while p.count('(?')and p.count('(')!=p.count(')'): p=p+')' if p.count('(')>p.count(')') else pattern()
    return q(p)
def rewrite(): return R.choice(["'<\\0>'","'<\\1>'","'\\2\\1'","'-'","''","'\\\\'","'é'","s","u","null","'\\'","'\\x'"][:R.choice([5,8,12])])
def flags(): return q(R.choice(['i','c','s','m','l','si','g','n p','is l','k','','z']))
def gflags(): return q(R.choice(['g','g','gi','gs','gl','i','g m']))
def subject(d=1): return R.choice(['s','s','l','l','t','u',"s||','||t","s||chr(10)||l",text()])
TEMPLATES={
 'o':['{S} ~ {X}','{S} !~ {X}','{S} ~* {X}','{S} !~* {X}','{S} similar to {X}','{S} not similar to {X}','regexp_matches({S},{X})','regexp_matches({S},{X},{O})','regexp_full_match({S},{X})','regexp_full_match({S},{X},{O})','{S} ~~ \'%a%\''],
 't':['regexp_replace({S},{X},{Z})','regexp_replace({S},{X},{Z},{G})','regexp_replace({S},{X},{Z},{G})','regexp_replace({S},{X},{Z},{O})','regexp_extract({S},{X})','regexp_extract({S},{X},{k})','regexp_extract({S},{X},{N})','regexp_extract({S},{X},{N},{O})','regexp_extract({S},{X},{O})'],
 'l':['regexp_extract_all({S},{X})','regexp_extract_all({S},{X},{N})','regexp_extract_all({S},{X},{N},{O})','regexp_extract_all({S},{X},{k})','string_split_regex({S},{X})','regexp_split_to_array({S},{X})','string_split_regex({S},{X},{O})',"regexp_extract({S},{X},['a','B'])","regexp_extract({S},{X},['a'],{O})","regexp_extract_all({S},{X},['a'])","regexp_extract_all({S},{X},['a','b'],{O})"],
}
FILLS={'S':subject,'X':reg,'Z':rewrite,'O':flags,'G':gflags,'N':lambda:R.choice(['0','1','1','2','null','9'])}
