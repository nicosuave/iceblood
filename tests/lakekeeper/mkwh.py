"""mkwh.py: makes two warehouses in Lakekeeper over moto's S3. 'strict' hands out temporary keys, and 'sign' only signs requests.
Keys belong to a user made in moto, so that moto can check signatures; they are left in key.json."""
from place import T,MOTO,LK
import boto3,json,urllib.request
kw=dict(endpoint_url=MOTO,aws_access_key_id='x',aws_secret_access_key='y',region_name='us-east-1')
i=boto3.client('iam',**kw); allow=json.dumps({"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"*","Resource":"*"}]})
i.create_user(UserName='lk'); i.put_user_policy(UserName='lk',PolicyName='a',PolicyDocument=allow); k=i.create_access_key(UserName='lk')['AccessKey']
role=i.create_role(RoleName='lake',AssumeRolePolicyDocument=allow)['Role']['Arn']; i.put_role_policy(RoleName='lake',PolicyName='a',PolicyDocument=allow)
json.dump(k,open(T+'/key.json','w'),default=str); boto3.client('s3',**kw).create_bucket(Bucket='lake')
def wh(name,**more):
    p={"type":"s3","bucket":"lake","key-prefix":name,"endpoint":MOTO,"sts-endpoint":MOTO,"region":"us-east-1","path-style-access":True,"flavor":"s3-compat","sts-enabled":True,"sts-role-arn":role}|more
    b={"warehouse-name":name,"storage-profile":p,"storage-credential":{"type":"s3","credential-type":"access-key","access-key-id":k['AccessKeyId'],"secret-access-key":k['SecretAccessKey']}}
    r=urllib.request.Request(LK+'/management/v1/warehouse',data=json.dumps(b).encode(),headers={'content-type':'application/json'})
    try: print(name,urllib.request.urlopen(r).read()[:200])
    except urllib.error.HTTPError as e: raise SystemExit(f'{name} {e.code} {e.read()[:800]}')
wh('strict'); wh('sign',**{'sts-enabled':False})
