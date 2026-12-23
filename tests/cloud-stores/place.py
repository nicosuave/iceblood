"""Where these scripts keep their data."""
import os,tempfile
T=os.path.abspath(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'))+'/cloud'
HERE=os.path.dirname(os.path.abspath(__file__))
os.makedirs(T,exist_ok=True)
