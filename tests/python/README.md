# Checks of the Python package

```sh
pip install pyarrow pandas polars
python tests/python/check.py ./iceblood          # the sources in python/ over that binary
python tests/python/check.py --installed         # an installed wheel and the engine in it
```

Takes about 15 seconds. Without pandas or Polars it skips their part. `tests/quick.sh` runs the first form on Linux, and CI the second one on
Linux, macOS and Windows with a wheel that it has just built. Checks of signals run on Unix only, and those of `fork` on Linux only.
