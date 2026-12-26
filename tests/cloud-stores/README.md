# Checks of stores and credentials

These run iceblood against stand-ins for Google Cloud Storage, Azure, S3 and the services that hand out their
credentials. The stand-ins check signatures, tokens and their ends, and can be slow, busy or break off. None of this
has run against the real services. All scripts take the binary first, keep their files in the temporary directory (or
`--work DIR`) and exit with 1 if something is wrong.

```sh
pip install -r tests/cloud-stores/requirements.txt
blood build iceblood.main --release -o iceblood
cd tests/cloud-stores

python reads.py ../../iceblood                       # every kind of credentials for Google, Azure and a REST catalog
python reads.py ../../iceblood LIFE=7 SLOW=2 CUT=5   # tokens that end during the query, and answers that break off
python writes.py ../../iceblood                      # create, insert 3 million rows, 8 writers at once, read back
python writes.py ../../iceblood FAIL=5               # every fifth request is answered 503
python writes.py ../../iceblood CUT=6                # every sixth write is done, but its answer is lost

python keys_in_secrets.py ../../iceblood             # the keys in CREATE SECRET for every store, and that none is ever printed

python web_tokens.py ../../iceblood                  # tokens of TYPE http secrets go to the servers in their SCOPE only, also after redirects

python hostile.py ../../iceblood                     # credential scoping, endpoint validation, response size limits

python copies.py ../../iceblood                      # COPY with little memory, so that files are sent in parts
python copies.py ../../iceblood FAIL=5               # the settings of writes.py work here too

python files.py ../../iceblood                       # files in no table: by name, pattern and directory, packed ones, attached tables
python files.py ../../iceblood LIFE=7 CUT=5 FAIL=5   # the settings of reads.py and writes.py together

python aws_chain.py ../../iceblood                   # forty ways to give credentials for AWS, compared with boto3
python aws_chain.py ../../iceblood LIFE=7 SLOW=2     # keys that end during the query
python aws_random.py ../../iceblood --cases 1000     # random mixtures of settings, compared with boto3
python aws_writes.py ../../iceblood
```

The first run makes the tables with PyIceberg. `stores.py` and `aws_stores.py` are the stand-ins and list their settings.
`credential_process` cases need `curl` and `sh`.

## Azurite

`writes.py` also runs on Microsoft's emulator of Azure. Give it the key that the scripts use, and make the container:

```sh
AZURITE_ACCOUNTS="devstoreaccount1:$(python -c 'import common; print(common.AZURE_KEY)')" \
  npx azurite-blob --skipApiVersionCheck --location /tmp/azurite
python -c 'import common; from azure.storage.blob import BlobServiceClient as B; B("http://127.0.0.1:10000/devstoreaccount1", common.AZURE_KEY, api_version="2023-11-03").create_container("lake")'
python writes.py ../../iceblood --azurite http://127.0.0.1:10000/devstoreaccount1
python copies.py ../../iceblood --azurite http://127.0.0.1:10000/devstoreaccount1
```

## moto

`copies.py` also runs on moto, which keeps S3's rules for uploads in parts:

```sh
pip install "moto[s3,server]" && moto_server -p 5055 &
curl -X PUT http://127.0.0.1:5055/new -d '<CreateBucketConfiguration><LocationConstraint>eu-west-1</LocationConstraint></CreateBucketConfiguration>'
python copies.py ../../iceblood --s3 http://127.0.0.1:5055
```

Google's emulator fake-gcs-server lacks the XML API's uploads, so it can't check writes.
