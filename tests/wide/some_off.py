#!/usr/bin/env python3
# Stands in for iceblood in other scripts: runs $ICEBLOOD with a random set of shortcuts left out, and adds the
# set and the query to $SOME_OFF_LOG if that is set.
import os,random,sys
S='skip counts ahead keys bar winners joined-winners late-joins early-groups fuse semi share plainly ranks text-index screen whole-windows parts leaps gather together window-limit empty'.split()
off=','.join(random.sample(S,1 if random.random()<.33 else random.randint(1,8)))
if log:=os.environ.get('SOME_OFF_LOG'):
    with open(log,'a') as f: f.write(off+' :: '+sys.argv[-1].replace('\n',' ')+'\n')
os.execv(os.environ['ICEBLOOD'],[os.environ['ICEBLOOD'],'--without',off,*sys.argv[1:]])
