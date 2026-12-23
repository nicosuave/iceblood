# Disk cache

`restart.py` runs each query three times, each time in a new process: without `--disk-cache`, while an empty one
fills, and from the full one. It compares the answers and prints the times and the bytes read and written.

```sh
python3 tests/disk-cache/restart.py ./iceblood WAREHOUSE DIRECTORY_OF_SQL_FILES
python3 tests/disk-cache/restart.py ./iceblood WAREHOUSE DIRECTORY_OF_SQL_FILES --size 600
python3 tests/disk-cache/restart.py ./iceblood WAREHOUSE DIRECTORY_OF_SQL_FILES --damage
```

With `--drop`, Linux forgets the files before the last run, so that it reads the disk and not memory. To see what a
slow disk does, run it in a group of the `blkio` controller with `blkio.throttle.read_bps_device` set.

The second keeps so little that files come and go, and checks that they never take more. The third changes a byte
in every other file before the last run. The warehouse must be remote, since local files are not cached; the store's
settings come from the environment. `apps/s3sim` is a store with the delays of a real one.
