# Google Cloud Storage, Azure, web servers and AWS credentials, without accounts

`strict.py` stands in for Google Cloud Storage, Azure Blob Storage, their token servers, a web server that redirects, and a REST catalog
that hands out short-lived credentials. `aws/awsim.py` does it for S3, STS, SSO, containers and EC2. Both check every signature and
token and refuse what the real ones would refuse. All keys in here are made up, or made on the spot by `mklake.py`; the one in
`emulators.py` is the public key of every Azurite. Nothing here has been run against the real services.

```sh
pip install -r ../requirements.txt
python mklake.py                             # 3 million rows for each store, once
export BIN=/path/to/iceblood
./all.sh "" plain                            # reads with 11 kinds of credentials
./all.sh "LIFE=7 SLOW=2 CUT=5 FAIL=9" hard   # short-lived tokens, slow and broken answers
./wall.sh "" plain                           # create, insert 3 million rows, 8 writers at once, read back
python aws/cases.py $BIN                     # where AWS credentials come from, against boto3
python aws/random_cases.py $BIN 60 1         # the same with random settings: number of cases, seed
python aws/insert.py $BIN                    # writes with keys that expire on the way
```

Each ends with an error when something is wrong. Data goes to `$ICEBLOOD_TESTS/cloud`, or `iceblood-tests/cloud` in the temporary
directory.

- `LIFE` is how many seconds a token lasts, `SLOW` how long a read takes, `CUT=n` cuts every nth answer short, `HANG=n` stalls it for 6 seconds,
  and `FAIL=n` answers it with 503. `LIFE` under 5 fails on purpose: renewals are at least 5 seconds apart.
- `case.sh` and `wcase.sh` run one of the cases of `all.sh` and `wall.sh`.
- `cases.py BIN "glue NAME"` uses a signed catalog. `NOBOTO=1 LIFE=7 SLOW=2` in the environment tests renewal.
- `emulators.py az|gs` makes the table in [Azurite](https://github.com/Azure/Azurite) (`azurite-blob --skipApiVersionCheck`) or
  [fake-gcs-server](https://github.com/fsouza/fake-gcs-server) (`-scheme http -port 4443 -filesystem-root DIR`), to check the stand-ins
  against programs we did not write. It needs `pip install adlfs gcsfs azure-storage-blob`. `write.py` writes to them too, but
  fake-gcs-server lacks the uploads that iceblood uses.
- `s3log.py PORT LOG` is a plain S3 server that logs each request.
