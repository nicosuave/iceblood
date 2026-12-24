"""DATE_SUB of months and longer units against DuckDB, over 160,000 pairs of moments either way round.

usage: date_sub.py ICEBLOOD
DuckDB counts them by one rule between TIMESTAMPs and by ICU's between TIMESTAMPTZs. The two differ near the ends of months only."""
import subprocess, sys
import duckdb

n = bad = 0
for zone in ('Australia/Lord_Howe', 'UTC'):
    C = duckdb.connect()
    C.execute(f"set timezone = '{zone}'")
    for t in ('timestamp', 'timestamptz'):
        for unit in ('month', 'quarter', 'year', 'decade', 'century'):
            q = f"""select sum(date_sub('{unit}', a, b) * (1 + (i * 31 + j) % 1009)) as x from (select i, ({t} '2020-01-31 12:00') + interval (i * 37) hour as a from range(400) r(i)),
                (select j, ({t} '2020-01-31 11:00') + interval (j * 41) hour as b from range(400) s(j))"""
            want = str(C.execute(q).fetchone()[0])
            p = subprocess.run([sys.argv[1], f"set timezone = '{zone}'; {q}"], capture_output=True, text=True)
            got = [l for l in p.stdout.split('\n') if l and not l.startswith('time_us=')][-1:]
            n += 1
            if got != [want]:
                bad += 1
                print('DIFFERS', zone, t, unit, '| duckdb', want, '| ours', got, p.stderr.strip()[-200:])
print(f'date_sub: {n} compared, {bad} differ')
sys.exit(1 if bad else 0)
