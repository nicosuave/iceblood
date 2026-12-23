from place import DATA
from pyiceberg.io.pyarrow import PyArrowFileIO
R=DATA
def m(p): return R+p[5:] if p.startswith('s3://') else p
class MapIO(PyArrowFileIO):
    def new_input(self,l): f=super().new_input(m(l)); f._location=l; return f
    def new_output(self,l): f=super().new_output(m(l)); f._location=l; return f
    def delete(self,l): super().delete(m(l if isinstance(l,str) else l.location))
