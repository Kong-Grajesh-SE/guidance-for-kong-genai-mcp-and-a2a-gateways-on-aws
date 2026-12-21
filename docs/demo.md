# Test and demo the finished gateway

Back to the [README](../README.md).

This page is for after Steps 1 to 6, with an extra beat if you did the optional Step 7. It shows how to check that everything works, then gives a 7-minute demo for a booth, a breakout or a customer call.

## 1. Check everything in one command

```bash
source $HOME/kong-aws-guide/env.sh
./scripts/verify.sh
```

Every line should say `PASS`:

| Check | What it proves |
|---|---|
| gateway answers (404 on `/`) | DNS, the NLB, TLS and Kong on Fargate are up. Nothing is published on `/`, so 404 is correct. |
| `/a2a` without a token, or with a bad one, is rejected | The `kong-identity` auth strategy is on the agent. Kong answered `401` without calling AWS. |
| `/a2a` with a token reaches the agent | Kong checked the token, signed the call with its task role, and AgentCore accepted it. |
| `/a2a` Agent Card points at the gateway | Kong rewrote the card, so callers never learn the AgentCore URL. |
| `/mcp` without a token is rejected; initialize, list and call work | The MCP Gateway turns REST endpoints into tools, behind the same identity. |
| `/llm` without a token is rejected; a call returns an answer | The LLM Gateway reaches Bedrock with the task role. |
| `/llm` guardrail blocks investment advice | The Bedrock Guardrail runs at the gateway. |

Before Step 5 or 6, skip those checks with `SKIP_MCP=1` or `SKIP_LLM=1`. After Step 7, add `CHECK_OTEL=1` to also check that X-Ray has traces and CloudWatch has `gen_ai.*` metrics. If your laptop can't resolve `kong-dp.<domain>` yet, the script falls back to the address public DNS returns. You can also set `KONG_IP` yourself.

To check the kongctl files without touching Konnect (for example after upgrading kongctl), run `./scripts/validate-config.sh`.

## 2. Before you present

- [ ] `./scripts/verify.sh` passes **on the network you'll present from**. The gateway stack allows only the IP you deployed from. At the venue, allow the venue's IP; parameters you don't override keep their current values:
  ```bash
  aws cloudformation deploy --region $AWS_REGION --stack-name $PROJECT-gateway \
    --template-file infra/02-ai-gateway-fargate.yaml --capabilities CAPABILITY_NAMED_IAM \
    --parameter-overrides AllowedIngressCidr=$(curl -s https://checkip.amazonaws.com)/32
  ```
  Use `AllowedIngressCidr=0.0.0.0/0` if the audience will call it too. Every endpoint still requires a token.
- [ ] Two browser tabs: Konnect → **AI Gateway** → `kong-aws` (Overview, then Analytics), and the [reference architecture](../images/architecture/01-reference-architecture.svg). After Step 7, a third: the CloudWatch dashboard `kong-aigw-ai-traffic`, set to the last 1 hour, auto-refresh 10 s.
- [ ] A terminal with a large font, `source $HOME/kong-aws-guide/env.sh` done, and the commands below in a scratch file.
- [ ] A fresh token: tokens last 15 minutes, so fetch one right before you start.
- [ ] A recording of a good run, in case the venue network fails.

```bash
tok() { curl -s -X POST "$ISSUER_URL/oauth/token" -d grant_type=client_credentials \
  -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET -d scope=ai-gateway | jq -r .access_token; }
export TOKEN=$(tok); GW=https://kong-dp.$AWS_DOMAIN
```

## 3. The 7-minute demo

**a. The picture (1 min).** Show the reference architecture.

> *"Agents make three kinds of calls: to models, to tools and to other agents. Here all three go through one Kong AI Gateway running on Fargate in our VPC. It's managed from Konnect, but our prompts never go there. And look at what isn't on this slide: any AWS access key. Kong talks to Bedrock and AgentCore with its IAM task role."*

**b. Nothing gets in without a token (30 s).**

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST $GW/llm/v1/chat/completions --json '{}'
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
curl -s $GW/llm/v1/chat/completions -H "Authorization: Bearer $TOKEN" \
  --json '{"model":"bedrock-chat","messages":[{"role":"user","content":"In one sentence: why put a gateway in front of LLMs?"}]}' \
  | jq -r '.choices[0].message.content'
```

> *"An OpenAI-format call, answered by a Bedrock model. The app doesn't know it's Bedrock, and has no IAM permissions."*

**e. The guardrail, at the gateway (1 min).**

```bash
curl -s $GW/llm/v1/chat/completions -H "Authorization: Bearer $TOKEN" \
  --json '{"model":"bedrock-chat","messages":[{"role":"user","content":"Which stock should I buy this week?"}]}' | jq
```

> *"That's our Bedrock Guardrail, the same one in the Bedrock console. Kong applied it, so every app gets it without a line of code, and the model was never called."*

**f. A tool call over MCP (1 min).** Run the initialize, `tools/list` and `tools/call` commands from [Step 5](../5-mcp-gateway.md#call-the-mcp-server). Use `query_sku`, not `sku`.

> *"A plain REST API became two MCP tools. Nobody wrote an MCP server. Same token, same gateway."*

**g. An agent on AgentCore, from anywhere (1 min).**

```bash
curl -s -X POST $GW/a2a -H "Authorization: Bearer $TOKEN" -H "A2A-Version: 1.0" \
  --json '{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{"messageId":"m1","role":"ROLE_USER","parts":[{"text":"hi"}]}}}' | jq
```

> *"This agent runs on AgentCore with IAM-only inbound auth. My laptop has no AWS credentials, and still got an answer: Kong checked my token, then signed the call with its own role. AgentCore sees exactly one principal it trusts."*

**h. One view of all of it (1 min).** In Konnect, open **AI Gateway** → `kong-aws` → **Analytics**.

> *"The model call with its tokens and cost, the tool call and the agent call, all under the same consumer, `demo-agent`. And all of this configuration is a handful of YAML files in Git."*

**i. Optional, after Step 7: the same traffic in CloudWatch (1 min).** Open the `kong-aigw-ai-traffic` dashboard, then **X-Ray traces** and one `/llm/v1` trace.

> *"And for the operations team: the same calls as OpenTelemetry. Token usage and latency in CloudWatch, one trace per request in X-Ray, with the model and token counts on it. It goes to the same place as your AgentCore and ECS telemetry, and it's signed with the same task role."*

Optional: show [`config/kongctl/06-llm-bedrock.yaml`](../config/kongctl/06-llm-bedrock.yaml), or loop Step 6's token-limit command until it returns `429`.

## 4. If something fails during the demo

| Symptom | Likely cause | Quick fix |
|---|---|---|
| `curl` hangs | The venue IP isn't allowed by `AllowedIngressCidr` | Use a hotspot, or switch to the recording |
| `401` with a token | The token expired | `export TOKEN=$(tok)` |
| `verify.sh` can't get a token | `CLIENT_ID`/`CLIENT_SECRET` not loaded | `source $HOME/kong-aws-guide/env.sh` |
| `/llm` returns `429` | You ran the token-limit loop recently | Wait for the minute to reset |
| `/a2a` returns `403` from AWS | Kong isn't signing with the task role | See [known issues](known-issues.md#design) |
| MCP calls say the session is unknown | `MCP_SESSION_SECRET` changed, or the session ID is from an earlier run | Initialize again |

See also [troubleshooting](troubleshooting.md) and [known issues](known-issues.md).
