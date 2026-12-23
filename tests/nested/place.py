"""Where these scripts keep their tables, and the other programs they need."""
import os,sys,tempfile
TESTS=os.path.abspath(os.environ.get('ICEBLOOD_TESTS') or os.path.join(tempfile.gettempdir(),'iceblood-tests'))
DATA=TESTS+'/buckets/' # each folder in it is a bucket of the simulated store
S3SIM=os.path.abspath(os.environ.get('S3SIM','s3sim')); ADBC=os.path.abspath(os.environ.get('ICEBLOOD_ADBC','libadbc_driver_iceblood.so'))
os.makedirs(DATA,exist_ok=True)
