import boto3, json, time, sys, secrets, getpass, urllib.request, zipfile, io
from pathlib import Path
sys.path.insert(0,'code')
from stack import template
session=boto3.Session(region_name='us-east-1')
cf=session.client('cloudformation')
file=Path('.live.json')
cmd=sys.argv[1]
if cmd=='create':
    if file.exists():sys.exit('Inventory exists. Check status first.')
    name='claim-'+secrets.token_hex(4)
    print('Creating',name,flush=True)
    sid=cf.create_stack(StackName=name,TemplateBody=json.dumps(template(name)),Capabilities=['CAPABILITY_IAM'])['StackId']
    file.write_text(json.dumps(dict(name=name,sid=sid)))
    cf.get_waiter('stack_create_complete').wait(StackName=sid,WaiterConfig=dict(Delay=5,MaxAttempts=100))
d=json.loads(file.read_text())
sid,name=d['sid'],d['name']
if cmd=='delete':
    info=cf.describe_stacks(StackName=sid)["Stacks"][0]
    b={v["OutputKey"]:v["OutputValue"] for v in info.get("Outputs",[])}.get("Bucket")
    if b and info["StackStatus"]!="DELETE_COMPLETE":
        session.resource("s3").Bucket(b).objects.filter(Prefix="reports/").delete()
    print('Removing only',name,flush=True)
    cf.delete_stack(StackName=sid)
    cf.get_waiter('stack_delete_complete').wait(StackName=sid,WaiterConfig=dict(Delay=5,MaxAttempts=110))
s=cf.describe_stacks(StackName=sid)['Stacks'][0]
print(name,s['StackStatus'],'us-east-1')
if cmd in ('status','create','delete','verify'):
    items=cf.list_stack_resources(StackName=sid)['StackResourceSummaries']
    for x in items:print(x['LogicalResourceId'].ljust(22),x['ResourceStatus'])
    print(len(items),'resources')
    sys.exit()
if s['StackStatus'] not in ('CREATE_COMPLETE','UPDATE_COMPLETE'):sys.exit('Inspect CloudFormation events')
d.update({x['OutputKey']:x['OutputValue'] for x in s['Outputs']})
if cmd=='user':
    c=session.client('cognito-idp')
    a=dict(UserPoolId=d['Pool'],Username='adjuster')
    password=getpass.getpass('Choose a unique 16+ character lab password (Aa1!): ')
    if len(password)<16:sys.exit('Too short')
    c.admin_create_user(**a,MessageAction='SUPPRESS',TemporaryPassword=password)
    c.admin_set_user_password(**a,Password=password,Permanent=True)
    print('adjuster',c.admin_get_user(**a)['UserStatus'])
elif cmd=='host':
    amp=session.client('amplify')
    target=dict(appId=d['SiteId'],branchName='main')
    job=amp.create_deployment(**target)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for f in Path('web').glob('*.*'):z.write(f,f.name)
        z.writestr('config.json',json.dumps({k:d[k] for k in ['Client','Api']}))
    try:
        with urllib.request.urlopen(urllib.request.Request(job['zipUploadUrl'],data=buf.getvalue(),method='PUT',
                 headers={'Content-Type':'application/zip'}),timeout=45) as res:print('Uploaded',res.status)
    except Exception:sys.exit('Check Amplify branch and retry')
    target['jobId']=job['jobId']
    amp.start_deployment(**target)
    for _ in range(60):
        status=amp.get_job(**target)['job']['summary']['status']
        print(status,flush=True)
        if status=='SUCCEED':print(d['Url']);break
        if status in ('FAILED','CANCELLED'):sys.exit('Inspect Amplify')
        time.sleep(4)
elif cmd=='inspect':
    m=session.client('lambda').get_event_source_mapping(UUID=d['Mapping'])
    print('Poller',m['State'],'batch size',m['BatchSize'],'max concurrency',m['ScalingConfig']['MaximumConcurrency'])
    print('Routes')
    for x in session.client('apigatewayv2').get_routes(ApiId=d['Api'].split('/')[2].split('.')[0])['Items']:
        print(' ',x['RouteKey'],x['AuthorizationType'])
    print('Targets')
    for x in cf.list_stack_resources(StackName=sid)['StackResourceSummaries']:
        if x['LogicalResourceId']=='Fanout':
            for target in session.client('events').list_targets_by_rule(EventBusName=name,Rule=x['PhysicalResourceId'].split('/')[-1].split('|')[-1])['Targets']:
                print(' ',target['Id'],target['Arn'].split(':')[2])
elif cmd=='proof':
    sq=session.client('sqs')
    for k in ['Review','Mailbox','Failed']:
        url=sq.get_queue_url(QueueName=name+'-'+k)['QueueUrl']
        msg=sq.receive_message(QueueUrl=url,VisibilityTimeout=0,WaitTimeSeconds=1).get('Messages',[])
        print(k,json.loads(msg[0]['Body']) if msg and k=='Failed' else json.loads(msg[0]['Body'])['detail'] if msg else 'empty')
    for x in session.client('logs').filter_log_events(logGroupName='/aws/lambda/'+name+'-Audit',filterPattern='REVIEW_READY')['events'][-4:]:
        print(x['message'].strip())
elif cmd=='files':
    for f in list(session.resource('s3').Bucket(d['Bucket']).objects.all())[:8]:
        print(f.key,f.size,'bytes')
    rows=session.resource('dynamodb').Table(name).scan(ConsistentRead=True)['Items']
    for x in sorted(rows,key=lambda r:r['created'])[:8]:
        print(x['pk'],x['mode'],x['status'],'attempt',x['attempt'],'event accepted',x.get('published',False))
elif cmd=='burst':
    import concurrent.futures
    fn=session.client('lambda')
    tag='peak-'+secrets.token_hex(3)
    def submit(i):
        event={'routeKey':'POST /jobs','body':json.dumps(dict(mode='async',id=tag+'-'+str(i),text='Synthetic claim. Hail cracked a windshield. Repair estimate pending. Case '+str(i)))}
        r=fn.invoke(FunctionName=name+'-Jobs',Payload=json.dumps(event).encode())
        return json.load(r['Payload']).get('statusCode')
    with concurrent.futures.ThreadPoolExecutor(30) as pool:
        print(tag,'accepted',list(pool.map(submit,range(30))).count(202),'of 30',flush=True)
    from collections import Counter
    for _ in range(40):
        rows=session.resource('dynamodb').Table(name).scan(ConsistentRead=True)['Items']
        c=Counter(x['status'] for x in rows if x['pk'].startswith(tag+'-'))
        print(time.strftime('%H:%M:%S'),dict(c),flush=True)
        if c['COMPLETED']==30:break
        time.sleep(2)
