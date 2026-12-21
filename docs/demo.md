# Test and demo the finished gateway

Back to the [README](../README.md).

This page is for after Steps 1 to 8, with an extra beat if you did the optional Step 9. It shows how to check that everything works, then gives a 8-minute demo for a booth, a breakout or a customer call.

## 1. Check everything in one command

```bash
source $HOME/kong-aws-guide/env.sh
./scripts/verify.sh
```

Every line should say `PASS`:

| Check | What it proves |
|---|---|
| gateway answers (404 on `/`) | DNS, the NLB, TLS and Kong on Fargate are up. Nothing is published on `/`, so 404 is correct. |
| `/a2a` without a token, or with a bad one, is rejected | The `kong-identity-oidc` auth strategy is on the agent. Kong answered `401` without calling AWS. |
| `/a2a` with a token reaches the agent | Kong checked the token, signed the call with its task role, and AgentCore accepted it. Any answer counts: the Step 4 stub's or the Step 7 agent's. |
| `/a2a` Agent Card points at the gateway | Kong rewrote the card, so callers never learn the AgentCore URL. |
| `/mcp` without a token is rejected; initialize, list and call work | The MCP Gateway turns the inventory API into tools, behind the same identity. |
| `/v1` without a token is rejected; a call returns an answer | The LLM Gateway reaches Nova Micro on Bedrock with the task role. |
| `/v1` guardrail blocks investment advice | The Bedrock Guardrail runs at the gateway. |
| `CHECK_RATE_LIMIT=1`: `/a2a` returns `429` | Step 8's limit stops a caller at Kong. Run it last: it spends the minute's allowance. |

Before Step 5 or 6, skip those checks with `SKIP_MCP=1` or `SKIP_LLM=1`. After Step 8, run `verify.sh` at most once a minute, or the agent check meets the rate limit. After Step 9, add `CHECK_OTEL=1` to also check that X-Ray has traces and CloudWatch has `gen_ai.*` metrics. If your laptop can't resolve `kong-dp.<domain>` yet, the script falls back to the address public DNS returns. You can also set `KONG_IP` yourself.

To check the kongctl files without touching Konnect (for example after upgrading kongctl), run `./scripts/validate-config.sh`.

## 2. Before you present

- [ ] `./scripts/verify.sh` passes **on the network you'll present from**.
  - **After Step 7**, the gateway accepts connections from anywhere, because the agent on AgentCore calls it. Every endpoint still requires a token. Leave it that way.
  - **Before Step 7**, it accepts only the IP you deployed from. At the venue, allow the venue's IP. Parameters you don't override keep their current values:
    ```bash
    aws cloudformation deploy --region $AWS_REGION --stack-name $PROJECT-gateway \
      --template-file infra/02-ai-gateway-fargate.yaml --capabilities CAPABILITY_NAMED_IAM \
      --parameter-overrides AllowedIngressCidr=$(curl -s https://checkip.amazonaws.com)/32
    ```
- [ ] Two browser tabs: Konnect → **AI Gateway** → `kong-aws-ai` (Overview, then Analytics), and the [reference architecture](../images/architecture/01-reference-architecture.svg). After Step 9, a third: the CloudWatch dashboard `kong-aigw-ai-traffic`, set to the last 1 hour, auto-refresh 10 s.
- [ ] A terminal with a large font, `source $HOME/kong-aws-guide/env.sh` done, and the commands below in a scratch file.
- [ ] Ten minutes before you start, run `ROUNDS=30 ./scripts/traffic.sh` so the Konnect (and CloudWatch) dashboards have data, and so the AgentCore runtime is warm. A cold runtime can take 10 to 20 seconds to answer the first call.
- [ ] A fresh token: tokens last 15 minutes, so fetch one right before you start.
- [ ] A recording of a good run, in case the venue network fails.

```bash
tok() { curl -s -X POST "$ISSUER_URL/oauth/token" -d grant_type=client_credentials \
  -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET -d scope=ai-gateway | jq -r .access_token; }
export TOKEN=$(tok); GW=https://kong-dp.$AWS_DOMAIN
```

## 3. The 8-minute demo

**a. The picture (1 min).** Show the reference architecture.

> *"Agents make three kinds of calls: to models, to tools and to other agents. Here all three go through one Kong AI Gateway running on Fargate in our VPC. It's managed from Konnect, but our prompts never go there. And look at what isn't on this slide: any AWS access key. Kong talks to Bedrock and AgentCore with its IAM task role."*

**b. Nothing gets in without a token (30 s).**

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST $GW/v1/chat/completions --json '{}'
curl -s -o /dev/null -w '%{http_code}\n' -X POST $GW/a2a --json '{}'
curl -s -o /dev/null -w '%{http_code}\n' -X POST $GW/mcp --json '{}'
```

> *"Three 401s, from the gateway. None of these calls reached AWS."*

**c. One token for everything (30 s).**

```bash
echo $TOKEN | jwt decode - | sed -n '/Token claims/,$p'
```

> *"A 15-minute client-credentials token from Kong Identity. It's the only credential this agent has."*

**d. A model call, through Bedrock (1 min).**

```bash
curl -s $GW/v1/chat/completions -H "Authorization: Bearer $TOKEN" \
  --json '{"model":"nova-micro","messages":[{"role":"user","content":"In one sentence: why put a gateway in front of LLMs?"}]}' \
  | jq -r '.choices[0].message.content'
```

> *"An OpenAI-format call, answered by a Bedrock model. The app doesn't know it's Bedrock, and has no IAM permissions."*

**e. The guardrail, at the gateway (1 min).**

```bash
curl -s $GW/v1/chat/completions -H "Authorization: Bearer $TOKEN" \
  --json '{"model":"nova-micro","messages":[{"role":"user","content":"Which stock should I buy this week?"}]}' | jq
```

> *"That's our Bedrock Guardrail, the same one in the Bedrock console. Kong applied it, so every app gets it without a line of code, and the model was never called."*

**f. A tool call over MCP (1 min).** Run the initialize, `tools/list` and `tools/call` commands from [Step 5](../5-mcp-gateway.md#call-the-mcp-server). Use `query_sku`, not `sku`.

> *"A plain REST API became two MCP tools. Nobody wrote an MCP server. Same token, same gateway."*

**g. An agent on AgentCore that uses the model and tools through Kong (1.5 min).**

```bash
curl -s -X POST $GW/a2a -H "Authorization: Bearer $TOKEN" \
  --json '{"jsonrpc":"2.0","id":"1","method":"message/send","params":{"message":{"kind":"message","messageId":"m1","role":"user","parts":[{"kind":"text","text":"Is KONG-456 in stock? And how many orders are pending?"}]}}}' \
  | jq -r '(.result.artifacts[]?.parts[]?, .result.parts[]?) | .text? // empty'
```

> *"This agent runs on AgentCore with IAM-only inbound auth. My laptop has no AWS credentials, and still got an answer: Kong checked my token, then signed the call with its own role. And look at the answer: out of stock, two pending orders. The agent asked Nova Micro through Kong, Nova asked for the inventory tools, the agent called them through Kong, and Nova wrote the answer through Kong. Four hops, one gateway, one identity."*

Before Step 7, the agent is the stub, and the same call returns `that's the response`.

**g2. Optional, after Step 8: a runaway caller (30 s).**

```bash
for i in $(seq 1 8); do curl -s -o /dev/null -w "$i: %{http_code}\n" -X POST $GW/a2a -H "Authorization: Bearer $TOKEN" \
  --json '{"jsonrpc":"2.0","id":"1","method":"message/send","params":{"message":{"kind":"message","messageId":"m1","role":"user","parts":[{"kind":"text","text":"hi"}]}}}'; done
```

> *"Each agent call fans out into model and tool calls. After a few, Kong answers 429 itself. AgentCore and Bedrock never see the extra calls, and the agent's code didn't change."*

**h. One view of all of it (1 min).** In Konnect, open **AI** → **Observability** → **Overview**.

> *"The model calls with their tokens and cost, the tool calls and the agent calls, all under the same Kong Identity client. Including the ones the agent made on its own. And all of this configuration is a handful of YAML files in Git."*

**i. Optional, after Step 9: the same traffic in CloudWatch (1 min).** Open the `kong-aigw-ai-traffic` dashboard, then **X-Ray traces** and one `/v1` trace.

> *"And for the operations team: the same calls as OpenTelemetry. Token usage and latency in CloudWatch, one trace per request in X-Ray, with the model and token counts on it. It goes to the same place as your AgentCore and ECS telemetry, and it's signed with the same task role."*

Optional: show [`config/kongctl/06-llm-bedrock.yaml`](../config/kongctl/06-llm-bedrock.yaml) or [`code/a2a/inventory_agent.py`](../code/a2a/inventory_agent.py): the agent knows only Kong's URL.

## 4. If something fails during the demo

| Symptom | Likely cause | Quick fix |
|---|---|---|
| `curl` hangs | Before Step 7: the venue IP isn't allowed by `AllowedIngressCidr` | Use a hotspot, or switch to the recording |
| `401` with a token | The token expired | `export TOKEN=$(tok)` |
| `verify.sh` can't get a token | `CLIENT_ID`/`CLIENT_SECRET` not loaded | `source $HOME/kong-aws-guide/env.sh` |
| `/v1` returns `429` | You ran the token-limit loop recently | Wait for the minute to reset |
| `/a2a` returns `429` | Step 8's limit: you called the agent more than 3 times in the last minute | Wait for the minute to reset |
| The agent's answer is generic or made up | It didn't reach the tools | See [Step 7's common problems](../7-agent-model-tools.md#common-problems) |
| `/a2a` returns `403` from AWS | Kong isn't signing with the task role | See [known issues](known-issues.md#design) |
| MCP calls say the session is unknown | `MCP_SESSION_SECRET` changed, or the session ID is from an earlier run | Initialize again |

See also [troubleshooting](troubleshooting.md) and [known issues](known-issues.md).
