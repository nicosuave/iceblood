"""limit.py LABEL=BIN ...: peak commit and time of queries that don't fit --memory."""
import os, re, subprocess, sys, ctypes
sys.argv, bins = ['bench.py', os.devnull], sys.argv[1:]
os.environ['ONLY'] = 'nothing at all'
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bench.py'), encoding='utf8').read().replace('m.peak / 1e6', 'm.most / 1e6')
g = {'__file__': os.path.abspath(__file__), '__name__': 'x'}; exec(src, g)
Q = {'sort': "select i, s from (select i, md5(i::varchar) s from range(12000000) t(i)) order by s offset 11999990", 'group': "select count(*), max(n) from (select hash(i) % 15000000 k, count(*) n, min(i) from range(20000000) t(i) group by 1)",
     'join': "select count(*), max(b.s) from (select i, md5(i::varchar) s from range(6000000) t(i)) a join (select i * 2 i, md5(i::varchar) s from range(6000000) t(i)) b using (i)",
     'window': "select max(r), count(*) from (select row_number() over (partition by hash(i) % 100000 order by hash(i + 1)) r from range(12000000) t(i))"}
for name, q in Q.items():
    for memory in (500, 1000, 4000):
        for b in bins:
            label, path = b.split('=', 1)
            rc, text, wall, user, system, faults, peak = g['spend']([path, '--no-init', '--memory', str(memory), q])
            print('L', name, memory, label, 'ok' if not rc else text[-150:].strip(), f'{wall:.2f} s, user {user:.1f}, sys {system:.1f}, peak commit {peak:.0f} MB', sep='\t', flush=True)
