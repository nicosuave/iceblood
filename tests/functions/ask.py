# ask.py < FILE: DuckDB's answer, types or error for each line, a list of expressions. For looking up what a function should do.
import duckdb,sys
c=duckdb.connect()
for q in sys.stdin.read().split('\n'):
    if not q.strip(): continue
    try: print(q,'=>',c.execute('select '+q).fetchall()[0], [str(d[1]) for d in c.description])
    except Exception as e: print(q,'=> ERR',str(e)[:110].replace('\n',' '))
