# The word rules of pkg/fts/words.blood, written again to check them.
def alone(c): return 0x3041<=c<=0x309f or 0x3400<=c<=0x4dbf or 0x4e00<=c<=0x9fff or 0xf900<=c<=0xfaff or 0x20000<=c<=0x3ffff
def kana(c): return 0x30a1<=c<=0x30ff or 0x31f0<=c<=0x31ff or 0xff66<=c<=0xff9f
def words(t):
    out=[]; cur=''; k=False
    for ch in t:
        c=ord(ch); w=ch.isalnum() if c>=128 else (ch.isascii() and ch.isalnum()); w=w or 0x300<=c<=0x36f
        if alone(c) or not w:
            if cur: out.append(cur); cur=''
            if alone(c): out.append(ch)
            continue
        if cur and kana(c)!=k: out.append(cur); cur=''
        if not cur: k=kana(c)
        cur+=ch.lower() if len(ch.lower())==1 else ch.lower()[0]
    if cur: out.append(cur)
    return out
_made={}
def stems(t,by):
    """The words of t, or their stems by the stemmer `by` of the package snowballstemmer."""
    if by is None: return words(t)
    import snowballstemmer
    c=_made.setdefault(by,(snowballstemmer.stemmer(by),{})); out=[]
    for w in words(t):
        if w not in c[1]: c[1][w]=c[0].stemWord(w)
        out.append(c[1][w])
    return out
def has(t,q,mode):
    if t is None: return None
    a,b=words(t),words(q)
    if not b: return False
    if mode=='any': return any(x in a for x in b)
    if mode=='all': return all(x in a for x in b)
    return any(a[i:i+len(b)]==b for i in range(len(a)))
