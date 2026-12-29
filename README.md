# Hands-on | Asynchronous Amazon Bedrock inference with SQS, EventBridge and the Claim Check pattern

**English** · [Português (Brasil)](README.pt-BR.md)

When you submit a document online, a receipt tells you it arrived. You can close the tab and come back for the result. That small convenience changes how you design an API that calls a generative AI model. What can the API promise before the model finishes?

We'll send the same report through two paths and measure how long the browser waits. Then we'll follow the work after the connection closes, submit 30 reports together and see where a report goes when processing fails twice.

**Intermediate · 30–45 min · us-east-1 · Standalone lab**

## The use case

A hailstorm leaves an insurance team with a backlog of vehicle damage reports. An adjuster opens **Claimline**, a small web app, to summarize what happened and identify missing details. The first report mentions a broken windshield and two photos. Does it include the repair estimate or the time of the incident?

Amazon Nova Micro reads an excerpt of the text. A person reviews the summary. The lab never analyzes the photos, determines coverage or authorizes payment.

## Architecture and message flow

![The two Lambda symbols labeled Jobs represent two entry points into the same function.](architecture/claims-en.png)

*The two Lambda symbols labeled Jobs represent two entry points into the same function.* · [Editable SVG](architecture/claims-en.svg)

1. **Sign in.** Amplify hosts the page. Cognito authenticates the adjuster.

2. **Submit.** API Gateway checks the JWT and forwards POST /jobs to Jobs. The browser generates the ID before sending the report.

3. **Store.** A conditional DynamoDB write reserves that ID. S3 stores the full text under `reports/<id>.txt`.

4. **Queue.** In async mode, Jobs sends just the ID and S3 key to Inbox. That reference is the claim check. Once SQS accepts it, the API returns 202.

5. **Consume.** Lambda polls Inbox and passes one message per invocation to Jobs. Repeated failures lead to the Failed queue.

6. **Summarize.** The worker retrieves the report and calls Converse. The synchronous path jumps from step 3 to this step inside the original invocation, keeping the request open.

7. **Publish.** Both paths save the summary in DynamoDB and send SummaryReady to EventBridge. The browser reads the result through the API.

8. **Distribute.** Review receives a task, Audit writes to CloudWatch Logs and SNS delivers a notification to Mailbox, another SQS queue. No email address is needed.

<details><summary>Sequence diagram</summary>

```mermaid
sequenceDiagram
    Client->>API: POST /jobs
    API->>Jobs: JWT verified
    Jobs->>DynamoDB: PutItem (conditional)
    Jobs->>S3: PutObject
    opt async
        Jobs->>Inbox: id + key
        Jobs-->>API: 202
        API-->>Client: id
        Inbox->>Jobs: Lambda event source mapping
    end
    Jobs->>S3: GetObject
    Jobs->>Bedrock: Converse
    Bedrock-->>Jobs: summary
    Jobs->>DynamoDB: COMPLETED
    Jobs->>EventBridge: SummaryReady
    EventBridge->>Audit: id
    EventBridge->>Review: id
    EventBridge->>SNS: id
    SNS->>Mailbox: id
    alt sync
        Jobs-->>API: 200
        API-->>Client: summary
    else async
        Client->>API: GET /jobs/{id}
        API->>Jobs: id
        Jobs->>DynamoDB: GetItem
        Jobs-->>API: status
        API-->>Client: status
    end
```

</details>

## Prerequisites

- An AWS sandbox account with CloudShell in **US East (N. Virginia)**. Git, Python 3 and boto3 are available there. No earlier exercise or local installation is required.

- Permission to deploy and remove the [stack](code/stack.py), create and pass IAM roles, deploy Amplify, manage the test user and inspect the resources. Allow the US cross-Region inference profile `us.amazon.nova-micro-v1:0` and its destination Regions.

- Use synthetic text only. The login page is public. This single-user demo shares one history across all authorized sessions.

**Cost.** Budget under US$1 for one short run with the provided samples and one burst. This is an estimate, not a spending cap. Model tokens, requests, logs, storage and hosting can incur charges. Remove the stack when done.

## Hands-on

### 1. Deploy the lab

#### Explore the project

📂 **bedrock-async-inference-lab/**<br>
├─ 📄 [`lab.py`](lab.py) — starts and inspects the lab<br>
├─ 📄 [`code/stack.py`](code/stack.py) — defines the infrastructure<br>
└─ 📄 [`code/handler.py`](code/handler.py) — handles claims

☁️ **What gets created** · `lab.py create` — API Gateway and Lambda accept claims. S3 holds payloads, SQS queues references and DynamoDB tracks progress. EventBridge routes events.

Sign in to the AWS console, select **us-east-1**, open **CloudShell** in the top bar and wait for the prompt. Run each line in order.

```bash
git clone https://github.com/higorbarbosa/bedrock-async-inference-lab.git
cd bedrock-async-inference-lab
ls -1
```

Check that the listing includes `lab.py`. If it’s missing, check your directory with `pwd` before continuing.

```bash
python3 lab.py create
```

Keep this directory and its hidden `.live.json` file until cleanup. It contains the stack identifier. If the terminal disconnects, return to this directory and run the following command.

```bash
python3 lab.py status
```

![Look for CREATE_COMPLETE next to the stack name. Your suffix will differ.](images/stack.png)

*Look for CREATE_COMPLETE next to the stack name. Your suffix will differ.*

### 2. Check the two entry points

Open **CloudFormation → Stacks**, choose the stack printed above and select **Resources**. Filter by `AWS::ApiGatewayV2`, then replace the filter with `AWS::Lambda`.

![One authorizer protects the write route and both read routes.](images/api.png)

*One authorizer protects the write route and both read routes.*

![Poller connects Inbox to Jobs. Audit runs separately when a summary is ready.](images/lambda.png)

*Poller connects Inbox to Jobs. Audit runs separately when a summary is ready.*

```bash
python3 lab.py inspect
```

![Check for Enabled, batch size 1, maximum concurrency 2 and three EventBridge targets.](images/routes.png)

*Check for Enabled, batch size 1, maximum concurrency 2 and three EventBridge targets.*

The concurrency limit applies to the SQS mapping. Direct HTTP requests can still invoke Jobs while two queue consumers are busy.

### 3. Publish Claimline and sign in

Filter Resources by `AWS::Cognito`. The pool holds the user and the app client allows the browser to sign in. Self-registration is disabled.

![Pool and Client belong to this deployment.](images/pool.png)

*Pool and Client belong to this deployment.*

```bash
python3 lab.py user
```

Choose a unique password with at least 16 characters, uppercase and lowercase letters, a number and a symbol. Input is hidden. Once you see **adjuster CONFIRMED**, publish the web files.

```bash
python3 lab.py host
```

Open the URL printed after **SUCCEED**. Use **adjuster** and the password you just set. Leave the sample text unchanged for both measurements.

![The page is public. Reading or submitting reports requires sign-in.](images/login.png)

*The page is public. Reading or submitting reports requires sign-in.*

### 4. Wait for a summary

Choose **Synchronous · wait for summary** and click **Submit report**. Read the receipt below the button and the summary in **Job details**. Can the reviewer tell which details are missing?

![The browser waited 1,192 ms for HTTP 200. The backend recorded 689 ms to the summary.](images/sync.png)

*The browser waited 1,192 ms for HTTP 200. The backend recorded 689 ms to the summary.*

We repeated the tests while capturing the screens. Your history starts empty. Follow the ID on your receipt, since the counters include all runs.

### 5. Accept work now and retrieve it later

Select **Asynchronous · queue for review** and submit again. The receipt describes what the API knew when it replied. The right panel shows a later read, so it may already say PROCESSING or COMPLETED.

![HTTP 202 arrived in 622 ms. Job cl-396d198b was still processing when the page queried it.](images/accepted.png)

*HTTP 202 arrived in 622 ms. Job cl-396d198b was still processing when the page queried it.*

Click **Refresh** and select the matching ID in **Job history**. You can sign out and return later. DynamoDB keeps the result available until cleanup.

![The receipt still says QUEUED. The same job finished in 831 ms on the backend.](images/summary.png)

*The receipt still says QUEUED. The same job finished in 831 ms on the backend.*

The browser got confirmation 570 ms earlier, yet the backend took 142 ms longer to produce the queued summary. The browser measures the POST round trip. The backend clock starts before storage and includes queue time where applicable. These two observations illustrate a trade-off, not a latency benchmark.

### 6. Repeat the request safely

Click **Replay same ID**. A conditional write prevents another submission for the same ID. The same text and mode return the stored status. Changing either while reusing the ID would return 409.

![Duplicate identifies the replay. The attempt count remains one.](images/duplicate.png)

*Duplicate identifies the replay. The attempt count remains one.*

SQS can deliver a message more than once. The worker skips inference for completed jobs. Concurrent deliveries and failures between writes still require care. In production, use conditional processing leases and a transactional outbox for reliable publication.

### 7. Follow a large document

Keep async selected. Click **Large sample**, check the byte counter and submit. You can also choose a synthetic UTF-8 text file up to 1,500,000 bytes.

![The 1,200,153-byte object has a short reference, reports/cl-b96ee388.txt.](images/pointer.png)

*The 1,200,153-byte object has a short reference, reports/cl-b96ee388.txt.*

[Jobs](code/handler.py) checks the SHA-256 digest of the S3 object against the one stored at submission. The API receives the full text, so upload time still matters. Only the S3 key and ID travel through Inbox. The consumer reads the object and passes just the first 4,000 characters to Nova Micro to limit cost. Information beyond that point is omitted.

![After Refresh, the same S3 key is visible beside the completed summary.](images/large.png)

*After Refresh, the same S3 key is visible beside the completed summary.*

```bash
python3 lab.py files
```

![Match a reports/ key with its DynamoDB ID. This command samples up to eight objects and eight records.](images/files.png)

*Match a reports/ key with its DynamoDB ID. This command samples up to eight objects and eight records.*

### 8. Trace the three deliveries

Filter CloudFormation resources by `AWS::Events`. The custom bus receives events from `lab.claims`. The Fanout rule distributes completion events without sending the report text.

![Bus receives the event. Fanout chooses the targets.](images/bus.png)

*Bus receives the event. Fanout chooses the targets.*

```bash
python3 lab.py proof
```

![Review and Mailbox contain completion messages. REVIEW_READY comes from Audit in CloudWatch Logs.](images/events.png)

*Review and Mailbox contain completion messages. REVIEW_READY comes from Audit in CloudWatch Logs.*

EventBridge acceptance alone cannot prove delivery. The command samples one message per queue with zero visibility timeout and leaves it available. Different queues can return different IDs. Allow time for logs to appear.

### 9. Isolate a failure

Reload and sign in if needed to restore the short sample. Choose **Failure test · retry and dead-letter** and submit once. Save the ID. This mode raises a deliberate error before inference. Turn on **Auto refresh** or click **Refresh** periodically.

```bash
python3 lab.py files
```

![The fault record reached FAILED on attempt two. No completion event was accepted for it.](images/attempt.png)

*The fault record reached FAILED on attempt two. No completion event was accepted for it.*

Select the failed ID. The left receipt always belongs to the last submission. **Job details** follows the selected row.

![The selected job has failed twice. The DLQ counter is still zero.](images/failed.png)

*The selected job has failed twice. The DLQ counter is still zero.*

The function timeout is 20 seconds. The queue hides a received message for 120 seconds. After two unsuccessful receives, SQS can move it to Failed when it becomes eligible again. Allow roughly four minutes or more from submission. Continue with the next step while you wait.

### 10. Submit 30 reports at once

```bash
python3 lab.py burst
```

This command invokes the Jobs Lambda directly with 30 simulated POST events using your CloudShell permissions. It tests the queue and worker, bypassing API Gateway and Cognito. Run it once. Each repetition can generate 30 more model calls.

![The first sample showed 28 queued, one processing and one complete. All 30 were complete 18 seconds after that sample.](images/burst.png)

*The first sample showed 28 queued, one processing and one complete. All 30 were complete 18 seconds after that sample.*

The script counts only IDs from this burst. **In flight** on the page can include invisible messages awaiting retry. Queue counts are approximate. To count all jobs in this small table, run the following from the lab directory.

```bash
TABLE=$(python3 -c 'import json; print(json.load(open(".live.json"))["name"])')
aws dynamodb scan --table-name "$TABLE" --select COUNT --consistent-read --region us-east-1
```

![Our table held 37 jobs including repeated experiments with new IDs. Replaying an ID added no row.](images/count.png)

*Our table held 37 jobs including repeated experiments with new IDs. Replaying an ID added no row.*

### 11. Verify the dead-letter queue

Refresh the page, select the failed job again and turn off automatic refresh.

![One message reached Failed. The two downstream queues each showed 36 successful deliveries.](images/dlq.png)

*One message reached Failed. The two downstream queues each showed 36 successful deliveries.*

```bash
python3 lab.py proof
```

![Failed contains cl-cf0796c4 and its S3 key. Compare that ID with the failed row.](images/proof.png)

*Failed contains cl-cf0796c4 and its S3 key. Compare that ID with the failed row.*

Redriving the unchanged fault sample would trigger the same error. Investigate the cause before replaying a failed workload.

### 12. Clean up

Sign out and close the app. Wait for active jobs to finish. In the original CloudShell directory, confirm the stack name before deletion.

```bash
python3 lab.py status
python3 lab.py delete
python3 lab.py verify
```

The script deletes objects under `reports/` in the stack bucket, then requests stack deletion. Check for **DELETE_COMPLETE** on the stack and all 33 resources. For a compact count, use this optional command.

```bash
python3 lab.py verify | awk 'NR==1 || $2!="DELETE_COMPLETE" {print;next} {n++} END{print n,"deleted"}'
```

![CloudFormation confirmed removal of all 33 resources in our run.](images/cleanup.png)

*CloudFormation confirmed removal of all 33 resources in our run.*

Only after verification, remove the disposable clone if you have no local changes. Use a fresh directory for a new run.

## Troubleshooting

- **AccessDenied** — Check the Jobs log group in CloudWatch and verify permissions for the inference profile and model in the destination Regions. A successful deployment alone does not test model access.

- **401 or expired session** — Sign in again. Check the existing job before resubmitting. A new submission generates a new ID.

- **QUEUED for several minutes** — Run `python3 lab.py inspect`, verify Poller is enabled and check the Jobs logs for ATTEMPT. If Inbox is empty, check the S3 object and Failed queue before deciding to retry.

- **Interrupted cleanup** — Check CloudFormation Events and run verify. If deletion failed, resolve the reported dependency and retry delete from the same directory. Keep the inventory file.

## Exam tips · AIP-C01 · Skill 2.4.1

- **Who owns the job?** Here, the application owns the ID, queue and retry policy. The worker waits for a synchronous Converse response. With [StartAsyncInvoke](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_StartAsyncInvoke.html), Bedrock returns an invocation ARN and writes output to S3 for supported models. Check model support before choosing that path.

- **Where does the queue help?** Inbox absorbs bursts. EventBridge routes completed work. A DLQ on Inbox only isolates processing failures on that path. Delivery failures to event targets need separate handling.

- **Batch or queue?** Thirty independent requests here each trigger their own inference. For an offline dataset with a shared deadline, evaluate [batch inference](https://docs.aws.amazon.com/bedrock/latest/userguide/batch-inference.html).

## Takeaways

If the adjuster needs to read the summary immediately, the synchronous route keeps the interaction simple. If the adjuster can move to the next report, a receipt and a durable history let the queue handle peaks. Measure both the wait for confirmation and the wait for useful output.

## References

- [Amazon Bedrock · Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html)

- [AWS Lambda · Amazon SQS](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)

- [Amazon EventBridge · Resource-based policies](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-use-resource-based.html)

- [Amazon Bedrock · Pricing](https://aws.amazon.com/bedrock/pricing/)

- [AWS Amplify · Pricing](https://aws.amazon.com/amplify/pricing/)

- [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/)
