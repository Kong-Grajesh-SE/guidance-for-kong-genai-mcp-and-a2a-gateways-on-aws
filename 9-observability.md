# Step 9 (optional): See Kong's AI traffic in AWS X-Ray and CloudWatch

[← Step 8](8-rate-limit.md) · **Step 9** · [README →](README.md#test-and-demo)

## Why this step

Konnect already shows every LLM, MCP and A2A request, with tokens and cost per consumer. But your operations team lives in **Amazon CloudWatch**. Their alarms, dashboards and on-call runbooks are there, and **AWS X-Ray** is where they follow a slow request. This step puts Kong's AI telemetry there too, next to the AgentCore, ECS and NLB data they already watch.

Kong AI Gateway speaks **OpenTelemetry**. Its spans and metrics follow the [OpenTelemetry GenAI semantic conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/), such as `gen_ai.request.model`, `gen_ai.usage.input_tokens` and `gen_ai.client.token.usage`. Kong adds its own for A2A and MCP traffic, such as `kong.a2a` spans and `kong.gen_ai.a2a.request.count`. The **AWS Distro for OpenTelemetry (ADOT)** collector delivers them to AWS, signing with the same task role Kong already uses. There's no new credential, and no telemetry agent to run on a host.

![Observability flow: a global OpenTelemetry policy makes Kong export spans and metrics for every LLM, MCP and A2A call to an ADOT collector sidecar on localhost:4318, which sends traces to AWS X-Ray and metrics to CloudWatch; a CloudWatch dashboard shows them, and Konnect analytics keeps working alongside](images/step9-observability/01-observability-flow.svg)

## What it does, in plain English

1. **Turns on the collector.** It re-deploys Step 2's stack with `EnableObservability=true`. That stack parameter, off by default, adds:
   - an **ADOT collector** container to each Fargate task, listening on `localhost:4318` only
   - Kong's request tracing (`KONG_TRACING_INSTRUMENTATIONS=request`, sampling every request)
   - an IAM policy that lets the task role write to X-Ray and to one CloudWatch log group, and nothing else
   - a **CloudWatch dashboard**, `kong-aigw-ai-traffic`
2. **Points Kong at it** with one global **OpenTelemetry AI Policy** ([`config/kongctl/09-observability.yaml`](config/kongctl/09-observability.yaml)). It covers every model, MCP server and agent without changing their files.
3. **Generates traffic**, then finds it as **traces in X-Ray** and **metrics in CloudWatch**.

## Before you start

- Steps 1 to 6 are complete (7 and 8 are optional for this step), and their variables are exported: `source $WORKDIR/env.sh`, plus `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT`.

---

## Turn on the collector

`aws cloudformation deploy` keeps the stack's current values for every parameter you don't override, so this changes only the observability switch:

```bash
aws cloudformation deploy \
  --region $AWS_REGION \
  --stack-name $PROJECT-gateway \
  --template-file infra/02-ai-gateway-fargate.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides EnableObservability=true
```

ECS rolls out new tasks, one at a time behind the NLB, so the gateway keeps serving. It takes about 3 minutes. Check that each task now runs three containers:

```bash
aws ecs describe-tasks --region $AWS_REGION --cluster $ECS_CLUSTER \
  --tasks $(aws ecs list-tasks --region $AWS_REGION --cluster $ECS_CLUSTER --service-name $PROJECT-dp --query 'taskArns[0]' --output text) \
  --query 'tasks[0].containers[].{name:name,status:lastStatus}' --output table
```

You should see `kong`, `inventory-api` and `adot-collector`, all `RUNNING`.

What the collector does, from its configuration in the stack (`AOT_CONFIG_CONTENT`):

| Signal | Received on | Exported to | Notes |
|---|---|---|---|
| Traces | OTLP/HTTP `localhost:4318` | **AWS X-Ray** (`awsxray` exporter) | `gen_ai.request.model`, `gen_ai.provider.name` and `kong.a2a.operation` become searchable annotations |
| Metrics | OTLP/HTTP `localhost:4318` | **CloudWatch** namespace `KongAIGateway`, through the `/kong-aigw/otel-metrics` log group (`awsemf` exporter) | Embedded Metric Format: CloudWatch extracts the metrics from the log events |

The collector container is marked non-essential. If it stops, Kong keeps serving traffic, and only the telemetry stops.

## Point Kong at the collector

[`09-observability.yaml`](config/kongctl/09-observability.yaml) declares one global policy:

```yaml
ai_gateway_policies:
  - ref: opentelemetry
    type: opentelemetry
    global: true                                   # every model, MCP server and agent
    config:
      traces_endpoint: http://localhost:4318/v1/traces
      resource_attributes:
        service.name: kong-ai-gateway
      metrics:
        endpoint: http://localhost:4318/v1/metrics
        enable_ai_metrics: true                    # tokens, cost, A2A, MCP
        enable_latency_metrics: true
        enable_request_metrics: true
        enable_consumer_attribute: true            # label metrics with the AI Consumer
```

Apply it with the earlier files:

```bash
kongctl apply -f config/kongctl/02-ai-gateway.yaml \
              -f config/kongctl/03b-auth-strategy.yaml \
              -f config/kongctl/04-a2a-agent.yaml \
              -f config/kongctl/05-mcp-server.yaml \
              -f config/kongctl/06-llm-bedrock.yaml \
              -f config/kongctl/08-rate-limit.yaml \
              -f config/kongctl/09-observability.yaml --auto-approve
```

## Generate some traffic

[`scripts/traffic.sh`](scripts/traffic.sh) sends a steady mix of LLM, MCP and A2A calls, accepted and rejected:

```bash
ROUNDS=10 ./scripts/traffic.sh
```

After Step 8, some `/a2a` calls come back `429`; those show up in the telemetry too. Metrics are pushed every 30 seconds and traces in small batches, so give it a minute.

## Traces in AWS X-Ray

List the traces from the last 10 minutes:

```bash
aws xray get-trace-summaries --region $AWS_REGION \
  --start-time $(( $(date +%s) - 600 )) --end-time $(date +%s) \
  --query 'TraceSummaries[].{id:Id,seconds:Duration,url:Http.HttpURL,status:Http.HttpStatus}' --output table
```

Each request through Kong is one trace: `/v1/chat/completions`, `/mcp`, `/a2a`. Open one and look at the attributes Kong recorded:

```bash
TRACE_ID=$(aws xray get-trace-summaries --region $AWS_REGION \
  --start-time $(( $(date +%s) - 600 )) --end-time $(date +%s) \
  --filter-expression 'http.url CONTAINS "/v1"' --query 'TraceSummaries[0].Id' --output text)

aws xray batch-get-traces --region $AWS_REGION --trace-ids $TRACE_ID --output json \
  | jq '.Traces[0].Segments[].Document | fromjson | {name, annotations, metadata}'
```

For a model call, look for the model, the provider and the input and output token counts. A2A calls carry a `kong.a2a` span with the operation and task state.

In the console: **CloudWatch** → **X-Ray traces** → **Traces**, or the **Trace map**, which shows `kong-ai-gateway` and the calls it makes.

## Metrics and the dashboard in CloudWatch

See which metrics Kong is sending:

```bash
aws cloudwatch list-metrics --region $AWS_REGION --namespace KongAIGateway \
  --query 'Metrics[].MetricName' --output text | tr '\t' '\n' | sort -u
```

Expect names such as `gen_ai.client.token.usage`, `gen_ai.server.request.duration`, `kong.gen_ai.a2a.request.count`, `kong.gen_ai.aws.guardrails.latency` and `mcp.server.operation.duration`. The full list is in Kong's [GenAI metrics reference](https://developer.konghq.com/ai-gateway/ai-otel-metrics/).

Open the dashboard:

```bash
aws cloudformation describe-stacks --region $AWS_REGION --stack-name $PROJECT-gateway \
  --query "Stacks[0].Outputs[?OutputKey=='DashboardUrl'].OutputValue" --output text
```

`kong-aigw-ai-traffic` shows:

- LLM tokens
- LLM latency
- A2A requests
- MCP operation duration
- Bedrock Guardrails latency
- Kong's recent errors from its logs

Its widgets use CloudWatch `SEARCH()` expressions, so they pick up every model and consumer Kong reports, without a fixed list of dimensions.

## Where to look for what

| Question | Konnect analytics | CloudWatch / X-Ray |
|---|---|---|
| Who spent how many tokens, and what did it cost? | ✅ per consumer, built in | Token metrics labelled by consumer |
| Why was this one request slow? | Request detail | ✅ the trace: Kong, guardrail and upstream time |
| Alert me when tokens per minute spike | | ✅ CloudWatch alarm on `gen_ai.client.token.usage` |
| One screen with Kong, AgentCore, ECS and the NLB | | ✅ your CloudWatch dashboards |

Keep both. Konnect answers governance and cost questions. CloudWatch puts Kong into the operations tooling your AWS teams already use.

## Costs and production settings

- **Sampling.** The stack traces every request (`TracingSamplingRate=1`), which is right for a demo. Under real load, set it to `0.01`–`0.1` with `--parameter-overrides TracingSamplingRate=0.05`. X-Ray charges per trace recorded.
- **Custom metrics.** CloudWatch bills each unique metric name and dimension combination as one custom metric. Kong labels metrics with model, provider and consumer, so many consumers means many combinations. To cap them, add `metric_declarations` to the `awsemf` exporter in the stack, listing the dimensions you want.
- **Payloads.** The policy exports metadata (models, token counts, durations), not prompts or responses. Kong's payload logging stays off (`logging.payloads: false` on every entity).

## Go further

- **Alarms**: a CloudWatch alarm on `gen_ai.client.token.usage` (Sum over 5 minutes) or on guardrail interventions, sent to SNS or your on-call tool.
- **Logs over OpenTelemetry**: the policy's `access_logs.endpoint` and `logs_endpoint` can send access and runtime logs to the collector too.
- **One trace across the agent**: with `propagation.inject` set to `aws` or `w3c`, Kong passes the trace context upstream. An agent instrumented with ADOT on AgentCore can then join the same trace.

---

## Verify

- `aws xray get-trace-summaries` lists traces for `/v1`, `/mcp` and `/a2a` after you run `traffic.sh`.
- `aws cloudwatch list-metrics --namespace KongAIGateway` lists `gen_ai.*` and `kong.gen_ai.*` metrics.
- The `kong-aigw-ai-traffic` dashboard shows data in its token and A2A widgets.

`CHECK_OTEL=1 ./scripts/verify.sh` adds these checks to the end-to-end script.

## Common problems

- **No traces and no metrics.** Check the collector's log: `aws logs tail /ecs/$PROJECT --region $AWS_REGION --since 10m --log-stream-name-prefix adot`.
  - `AccessDenied` means the task role is missing the step's policy. Check that the stack update finished with `EnableObservability=true`.
  - Nothing at all in that log means the tasks predate the update. Check for three containers, as shown above.
- **Kong's log shows connection errors to `localhost:4318`.** The policy is applied but the collector isn't running, usually because observability was turned off in the stack while the policy stayed. Turn it back on, or remove the policy (see below).
- **Metrics appear, but no traces.** `KONG_TRACING_INSTRUMENTATIONS` is missing from the `kong` container (the tasks predate the update), or `TracingSamplingRate` is `0`.
- **Traces appear, but no `gen_ai` attributes.** Only LLM requests carry them. Make sure your traffic included `/v1` calls.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-9-observability).

## Tearing this step down

Remove the policy first, so Kong stops exporting. kongctl has no single-policy delete, so use the Konnect API through `kongctl api`:

```bash
GW_ID=$(kongctl get ai-gateway kong-aws-ai --output json --jq '.id' -r)
POLICY_ID=$(kongctl get ai-gateway policies --gateway-name kong-aws-ai opentelemetry --output json --jq '.id' -r)
kongctl api delete /v1/ai-gateways/$GW_ID/policies/$POLICY_ID
```

Then turn the collector off. This also removes the dashboard, the IAM policy and the metrics log group:

```bash
aws cloudformation deploy --region $AWS_REGION --stack-name $PROJECT-gateway \
  --template-file infra/02-ai-gateway-fargate.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides EnableObservability=false
```

The full teardown in [docs/teardown.md](docs/teardown.md) removes all of this anyway. CloudWatch keeps metrics already recorded until they expire. X-Ray keeps traces for 30 days.

[← Step 8](8-rate-limit.md) · **Step 9** · [README →](README.md#test-and-demo)
