"""Generate an isolated stack. No dependencies on other labs."""
from pathlib import Path
import json

def template(n):
    resources={}
    def add(k,typ,**props):
        resources[k]=dict(Type='AWS::'+typ,Properties=props)
        return {'Ref':k}
    def attr(k,key='Arn'):
        return {'Fn::GetAtt':[k,key]}
    def sub(s):
        return {'Fn::Sub':s.replace('@{','${')}
    def allow(a,r):
        return dict(Effect='Allow',Action=a,Resource=r)
    site=add('Site','Amplify::App',Name=n,Platform='WEB')
    add('Main','Amplify::Branch',AppId=attr('Site','AppId'),BranchName='main',EnableAutoBuild=False)
    url=sub('https://main.@{Site.DefaultDomain}')
    pool=add('Pool','Cognito::UserPool',UserPoolName=n,
             AdminCreateUserConfig=dict(AllowAdminCreateUserOnly=True),MfaConfiguration='OFF')
    app=add('Client','Cognito::UserPoolClient',UserPoolId=pool,ClientName=n,GenerateSecret=False,
            ExplicitAuthFlows=['ALLOW_USER_PASSWORD_AUTH','ALLOW_REFRESH_TOKEN_AUTH'],AccessTokenValidity=1)
    db=add('Data','DynamoDB::Table',TableName=n,BillingMode='PAY_PER_REQUEST',
           KeySchema=[dict(AttributeName='pk',KeyType='HASH')],
           AttributeDefinitions=[dict(AttributeName='pk',AttributeType='S')])
    bucket=add('Files','S3::Bucket',PublicAccessBlockConfiguration=dict(BlockPublicAcls=True,BlockPublicPolicy=True,IgnorePublicAcls=True,RestrictPublicBuckets=True))
    bus=add('Bus','Events::EventBus',Name=n)
    topic=add('Notice','SNS::Topic',TopicName=n)
    for k in ('Failed','Review','Mailbox'):
        add(k,'SQS::Queue',QueueName=n+'-'+k)
    inbox=add('Inbox','SQS::Queue',QueueName=n+'-Inbox',VisibilityTimeout=120,
        RedrivePolicy=dict(deadLetterTargetArn=attr('Failed'),maxReceiveCount=2))
    def policy(k,service,source):
        add(k+'Access','SQS::QueuePolicy',Queues=[{'Ref':k}],PolicyDocument=dict(Version='2012-10-17',Statement=[
            dict(Effect='Allow',Principal=dict(Service=service+'.amazonaws.com'),Action='sqs:SendMessage',
            Resource=attr(k),Condition={'ArnEquals':{'aws:SourceArn':source}})]))
    policy('Mailbox','sns',topic)
    add('Subscription','SNS::Subscription',Protocol='sqs',TopicArn=topic,Endpoint=attr('Mailbox'),RawMessageDelivery=True)
    add('NotifyAccess','SNS::TopicPolicy',Topics=[topic],PolicyDocument=dict(Version='2012-10-17',Statement=[
        dict(Effect='Allow',Principal=dict(Service='events.amazonaws.com'),Action='sns:Publish',Resource=topic)]))
    def fn(k,perm,env):
        logs=k+'Logs'
        add(logs,'Logs::LogGroup',LogGroupName='/aws/lambda/'+n+'-'+k,RetentionInDays=1)
        add(k+'Role','IAM::Role',AssumeRolePolicyDocument=dict(Version='2012-10-17',Statement=[
            dict(Effect='Allow',Principal=dict(Service='lambda.amazonaws.com'),Action='sts:AssumeRole')]),
            Policies=[dict(PolicyName='claims',PolicyDocument=dict(Version='2012-10-17',Statement=perm+
                [allow(['logs:CreateLogStream','logs:PutLogEvents'],attr(logs))]))])
        return add(k,'Lambda::Function',FunctionName=n+'-'+k,Role=attr(k+'Role'),Runtime='python3.13',
            Handler='index.'+k.lower(),Code=dict(ZipFile=Path(__file__).with_name('handler.py').read_text()),
            MemorySize=512,Timeout=20,Environment=dict(Variables=env))
    audit=fn('Audit',[],dict(LAB=n))
    add('Fanout','Events::Rule',EventBusName=bus,EventPattern={'source':['lab.claims'],'detail-type':['SummaryReady']},
        Targets=[dict(Id='Audit',Arn=attr('Audit')),dict(Id='Notify',Arn=topic),dict(Id='Review',Arn=attr('Review'))])
    policy('Review','events',attr('Fanout'))
    add('AuditAccess','Lambda::Permission',Action='lambda:InvokeFunction',FunctionName=audit,Principal='events.amazonaws.com',SourceArn=attr('Fanout'))
    jobs=fn('Jobs',[
        allow(['dynamodb:GetItem','dynamodb:PutItem','dynamodb:UpdateItem','dynamodb:Scan'],attr('Data')),
        allow(['s3:PutObject','s3:GetObject'],sub('@{Files.Arn}/reports/*')),
        allow(['sqs:'+a for a in ['GetQueueAttributes','ReceiveMessage','DeleteMessage','SendMessage']],attr('Inbox')),
        allow('sqs:GetQueueAttributes',[attr(k) for k in ('Failed','Mailbox','Review')]),
        allow('events:PutEvents',attr('Bus')),
        allow('bedrock:InvokeModel',[sub('arn:aws:bedrock:us-east-1:@{AWS::AccountId}:inference-profile/us.amazon.nova-micro-v1:0'),
            'arn:aws:bedrock:us-*::foundation-model/amazon.nova-micro-v1:0'])],
        dict(TABLE=db,BUCKET=bucket,BUS=bus,INBOX=inbox,FAILED={'Ref':'Failed'},REVIEW={'Ref':'Review'},MAILBOX={'Ref':'Mailbox'}))
    add('Poller','Lambda::EventSourceMapping',FunctionName=jobs,EventSourceArn=attr('Inbox'),BatchSize=1,ScalingConfig=dict(MaximumConcurrency=2))
    api=add('Api','ApiGatewayV2::Api',Name=n,ProtocolType='HTTP',CorsConfiguration=dict(AllowOrigins=[url],AllowHeaders=['authorization','content-type'],AllowMethods=['GET','POST']))
    auth=add('Jwt','ApiGatewayV2::Authorizer',ApiId=api,Name='Cognito',AuthorizerType='JWT',
        IdentitySource=['$request.header.Authorization'],JwtConfiguration=dict(Audience=[app],Issuer=sub('https://cognito-idp.us-east-1.amazonaws.com/@{Pool}')))
    add('Access','Lambda::Permission',Action='lambda:InvokeFunction',FunctionName=jobs,Principal='apigateway.amazonaws.com',
        SourceArn=sub('arn:aws:execute-api:us-east-1:@{AWS::AccountId}:@{Api}/*'))
    integ=add('Integration','ApiGatewayV2::Integration',ApiId=api,IntegrationType='AWS_PROXY',PayloadFormatVersion='2.0',IntegrationUri=attr('Jobs'))
    for i,r in enumerate(['POST /jobs','GET /jobs','GET /jobs/{id}']):
        add('Route'+str(i),'ApiGatewayV2::Route',ApiId=api,RouteKey=r,Target={'Fn::Join':['/', ['integrations',integ]]},
            AuthorizationType='JWT',AuthorizerId=auth,AuthorizationScopes=['aws.cognito.signin.user.admin'])
    add('Stage','ApiGatewayV2::Stage',ApiId=api,StageName='lab',AutoDeploy=True,DefaultRouteSettings=dict(ThrottlingBurstLimit=10,ThrottlingRateLimit=5))
    out=dict(SiteId=attr('Site','AppId'),Url=url,Pool=pool,Client=app,Api=attr('Api','ApiEndpoint'),Bucket=bucket,Mapping={'Ref':'Poller'})
    return dict(Resources=resources,Outputs={k:dict(Value=v) for k,v in out.items()})
