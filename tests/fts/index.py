# Makes an index of the table of mk.py, for the scripts beside this one.
import os,re,shutil,subprocess,sys,tempfile
# The rows that a table with `holes` loses after it is indexed, all by position.
HOLES='id % 5 = 1'
def over(B,D,how):
    """A lake with an index of the words that B makes and one of their English stems, without positions if `how` is `words` and of a table without deletes if it is `fresh`, or with position deletes alone if it has `holes`, and what removes it again."""
    # A copy of the metadata gets the index, so that the table itself stays as it is.
    lake=tempfile.mkdtemp(prefix='fts-'); m=lake+'/docs/metadata'
    if how in ('fresh','holes'):
        # The same rows in a table that iceblood writes, which has no equality deletes: those turn off counting from metadata.
        for q in [f'create table docs as select * from "{D}/lake/docs"','create index on docs using text (s)',"create index on docs using text (s) with (stemmer = 'english')"]+(['delete from docs where '+HOLES] if how=='holes' else []):
            r=subprocess.run([B,'--folder',lake,q],capture_output=True,text=True)
            if r.returncode: sys.exit('no table: '+r.stderr)
        return lake,lambda: shutil.rmtree(lake)
    shutil.copytree(D+'/lake/docs/metadata',m)
    for more in ([],["stemmer = 'english'"]):
        o=more+(['positions = false'] if how=='words' else [])
        r=subprocess.run([B,'--folder',lake,'create index on docs using text (s)'+(f" with ({', '.join(o)})" if o else '')],capture_output=True,text=True)
        if r.returncode: sys.exit('no index: '+r.stderr)
    def drop():
        for f in {x for v in os.listdir(m) if v.endswith('.metadata.json') for x in re.findall(r'"statistics-path":"file://([^"]+)"',open(m+'/'+v).read())}: os.remove(f)
        shutil.rmtree(lake)
    return lake,drop
