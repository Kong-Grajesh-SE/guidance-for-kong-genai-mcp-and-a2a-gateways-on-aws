# Step 7: Connect the agent to the model and tools

[← Step 6](6-llm-gateway-bedrock.md) · **Step 7** · [Step 8 →](8-rate-limit.md)

## Why this step

Steps 4, 5 and 6 each put one kind of AI traffic behind Kong: an agent at `/a2a`, MCP tools at `/mcp` and a model at `/v1`. On their own they're three separate front doors. The Step 4 agent is a stub that returns `that's the response`, and it never calls the model or the tools.

Real agents do all three in one request. A user asks the agent a question, the agent asks a model what to do, the model asks for a tool, the agent calls the tool, and the model writes the answer. This step replaces the stub with an agent that works that way, and sends **every hop through Kong**. Each hop gets the same Kong Identity token check, shows up in the same Konnect analytics, and can be limited by the same policies.

## What it does, in plain English

1. **Opens the gateway to AgentCore.** The agent runs on AWS-managed infrastructure and calls Kong's public endpoint. The stack's ingress rule widens from your IP to everyone. Every endpoint still requires a Kong Identity token.
2. **Replaces the stub agent on AgentCore** with a [Strands](https://strandsagents.com/) agent, [`code/a2a/inventory_agent.py`](code/a2a/inventory_agent.py). It calls the `nova-micro` model at `/v1` and the inventory tools at `/mcp`, both through Kong, with its own Kong Identity token. Its client secret goes in **AWS Secrets Manager**, readable only by the agent's IAM role.
3. **Asks the agent a question through `/a2a`** and follows the request through all three routes.

The request path:

```
you ──/a2a──► Kong ──SigV4──► AgentCore: inventory agent
                                 ├──/v1──► Kong ──SigV4──► Amazon Nova Micro   (what should I do?)
                                 ├──/mcp─► Kong ─────────► inventory API        (check_inventory, list_orders)
                                 └──/v1──► Kong ──SigV4──► Amazon Nova Micro   (write the answer)
```

No tool or model is configured inside the agent. It knows only Kong's URL and how to get a token.

![Agent flow: a caller sends an A2A request to Kong; Kong signs it to the inventory agent on AgentCore; the agent calls Kong's /v1 for Nova Micro and Kong's /mcp for the inventory tools, each with a Kong Identity token](images/step7-agent/01-agent-flow.svg)

## Before you start

- Steps 1 to 6 are complete, and their variables are exported (`source $WORKDIR/env.sh`, plus `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT`). Check the ones this step uses:

  ```bash
  for v in AWS_REGION PROJECT AWS_DOMAIN WORKDIR AGENTCORE_URL AGENTCORE_ID ISSUER_URL CLIENT_ID CLIENT_SECRET; do
    printenv $v > /dev/null && echo "ok      $v" || echo "MISSING $v"; done
  ```

- The `agentcorekong` project folder from Step 4 is in `$WORKDIR`.
- Your AWS identity can create Secrets Manager secrets and IAM policies.

> **Tested.** This agent, its dependencies and the question below were run end to end on the EKS version of this guide (`kong/kong-ai-gateway:2.3.1`, Strands `1.57`, `bedrock-agentcore` `1.24`). On Fargate, the Kong configuration is the same; the differences are the ingress rule and where the inventory API runs.

---

## Let AgentCore reach the gateway

So far the NLB accepts connections only from your IP (`AllowedIngressCidr`). The agent on AgentCore Runtime calls `https://kong-dp.<your domain>` from AWS-managed addresses that you can't list in advance, so allow everyone. Parameters you don't override keep their current values:

```bash
aws cloudformation deploy --region $AWS_REGION --stack-name $PROJECT-gateway \
  --template-file infra/02-ai-gateway-fargate.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides AllowedIngressCidr=0.0.0.0/0
```

This is safe to do because nothing on the gateway works without a Kong Identity token (Steps 4 to 6 each checked `401` without one). [Step 8](8-rate-limit.md) adds a rate limit on top. To keep the gateway private instead, run the agent in AgentCore's VPC mode (see the [AgentCore developer guide](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/)) and make the NLB internal: the same Kong configuration works.

## Check the tools return real data

The MCP server from Step 5 already calls the inventory API. Ask for a product that's out of stock, the way the agent will:

```bash
export TOKEN=$(curl -s -X POST "$ISSUER_URL/oauth/token" -d grant_type=client_credentials \
  -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET -d scope=ai-gateway | jq -r .access_token)
MCP=(-H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream")
curl -s -D $WORKDIR/mcp-headers.txt -o /dev/null -X POST https://kong-dp.$AWS_DOMAIN/mcp "${MCP[@]}" \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1.0"}}}'
MCP+=(-H "Mcp-Session-Id: $(grep -i '^mcp-session-id:' $WORKDIR/mcp-headers.txt | awk '{print $2}' | tr -d '\r')")
curl -s -X POST https://kong-dp.$AWS_DOMAIN/mcp "${MCP[@]}" \
  --data '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"check_inventory","arguments":{"query_sku":"KONG-456"}}}'
```

> **Checkpoint: the tools return real data.** The result's `content` includes `"in_stock": 0` and `"restock_date": "2026-12-15"` for the Kong sticker pack.

## Replace the stub agent

Move into the Step 4 project, copy in the new agent and its dependencies, and refresh the lockfile. The Step 4 lockfile pins the newer A2A SDK that the stub needed, and this agent uses the version the Strands template expects:

```bash
cd $WORKDIR/agentcorekong
cp <path-to-this-repo>/code/a2a/inventory_agent.py app/agent/
cp <path-to-this-repo>/code/a2a/inventory-agent-pyproject.toml app/agent/pyproject.toml
(cd app/agent && uv lock)
```

### Store the agent's credentials in Secrets Manager

The agent needs a Kong Identity client ID and secret to get tokens. Instead of putting the secret in the runtime's environment variables, where anyone who can read the runtime's settings would see it, store both in **AWS Secrets Manager**. The agent reads them at start-up with its own IAM role.

```bash
export AGENT_SECRET_ARN=$(aws secretsmanager create-secret --region $AWS_REGION \
  --name $PROJECT/inventory-agent \
  --description "Kong Identity client for the Step 7 inventory agent" \
  --secret-string "$(jq -n --arg id "$CLIENT_ID" --arg s "$CLIENT_SECRET" '{client_id: $id, client_secret: $s}')" \
  --query ARN --output text)
echo "$AGENT_SECRET_ARN"
```

If it says the secret already exists, get its ARN and update its value instead:

```bash
export AGENT_SECRET_ARN=$(aws secretsmanager describe-secret --region $AWS_REGION --secret-id $PROJECT/inventory-agent --query ARN --output text)
aws secretsmanager put-secret-value --region $AWS_REGION --secret-id "$AGENT_SECRET_ARN" \
  --secret-string "$(jq -n --arg id "$CLIENT_ID" --arg s "$CLIENT_SECRET" '{client_id: $id, client_secret: $s}')"
```

Create an IAM policy that allows reading that one secret and nothing else:

```bash
export AGENT_SECRET_POLICY_ARN=$(aws iam create-policy \
  --policy-name $PROJECT-inventory-agent-secret \
  --policy-document "$(jq -n --arg arn "$AGENT_SECRET_ARN" '{Version: "2012-10-17", Statement: [{Effect: "Allow", Action: "secretsmanager:GetSecretValue", Resource: $arn}]}')" \
  --query Policy.Arn --output text)
echo "$AGENT_SECRET_POLICY_ARN"
echo "export AGENT_SECRET_ARN=$AGENT_SECRET_ARN AGENT_SECRET_POLICY_ARN=$AGENT_SECRET_POLICY_ARN" >> $WORKDIR/env.sh
```

### Configure the runtime

Point the runtime at the new file, and give it Kong's URL, the issuer URL and the secret's ARN (not the secret) as environment variables. `additionalPolicies` attaches the policy to its execution role. The AgentCore CLI's CDK deployment does that, so you don't edit the role by hand.

```bash
jq --arg kong "https://kong-dp.$AWS_DOMAIN" --arg iss "$ISSUER_URL" --arg secret "$AGENT_SECRET_ARN" --arg policy "$AGENT_SECRET_POLICY_ARN" \
  '.runtimes[0].entrypoint = "inventory_agent.py"
   | .runtimes[0].envVars = [
       {"name": "KONG_URL", "value": $kong},
       {"name": "ISSUER_URL", "value": $iss},
       {"name": "AGENT_SECRET_ARN", "value": $secret}]
   | .runtimes[0].additionalPolicies = [$policy]' \
  agentcore/agentcore.json > agentcore/ac.tmp && mv agentcore/ac.tmp agentcore/agentcore.json
jq '.runtimes[0] | {entrypoint, envVars: [.envVars[].name], additionalPolicies}' agentcore/agentcore.json
```

You should see the entrypoint `inventory_agent.py`, the three variable names and your policy ARN. No client ID or secret appears in `agentcore.json` or in the runtime's settings in AWS.

> **About the client.** For this guide the agent reuses the Step 3 `demo-agent` client, so it and your `curl` commands share one identity. In production, give each agent its own Kong Identity client, by adding one to [`03a-kong-identity.yaml`](config/kongctl/03a-kong-identity.yaml). Kong can then limit or revoke each agent on its own. [AgentCore Identity](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/identity.html) can go one step further: AWS fetches the tokens, and the agent never sees the secret at all.

### What the agent does

[`code/a2a/inventory_agent.py`](code/a2a/inventory_agent.py) is about 70 lines:

- `get_client_credentials()` reads the client ID and secret from Secrets Manager once, with the runtime's IAM role.
- `get_token()` gets a Kong Identity token with the client credentials grant, the same call you've run by hand since Step 3, and reuses it until it nearly expires.
- The **model** is Strands' `OpenAIModel`, pointed at `https://kong-dp.<your domain>/v1` with `model_id="nova-micro"` and `temperature` 0. The OpenAI client sends the token as `Authorization: Bearer`, which is what Kong checks.
- The **tools** come from Strands' `MCPClient`, connected to `https://kong-dp.<your domain>/mcp` with the same token. The agent discovers `check_inventory` and `list_orders` from Kong at runtime. Nothing about them is hard-coded in the agent.
- `serve_a2a` publishes it as an A2A agent on AgentCore, like the Step 4 template.

## Deploy the new agent

The runtime keeps its name, `agent`, so it keeps its ARN. `AGENTCORE_URL` and the Step 4 agent on Kong don't change.

```bash
agentcore deploy --region us-west-2
aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id $AGENTCORE_ID --region us-west-2 --query status --output text
cd <path-to-this-repo>
```

The deploy takes a few minutes and ends with `Deploy to AWS Complete`. The status command should print `READY`.

## Ask the agent through Kong

This agent is built on the A2A 0.3 SDK that the Strands template uses, so send an A2A 0.3 `message/send`. The Step 4 stub accepted both formats:

```bash
export TOKEN=$(curl -s -X POST "$ISSUER_URL/oauth/token" -d grant_type=client_credentials \
  -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET -d scope=ai-gateway | jq -r .access_token)
curl -s -X POST https://kong-dp.$AWS_DOMAIN/a2a -H "Authorization: Bearer $TOKEN" \
  --json '{
    "jsonrpc": "2.0",
    "id": "1",
    "method": "message/send",
    "params": {
      "message": {
        "kind": "message",
        "messageId": "msg-001",
        "role": "user",
        "parts": [{"kind": "text", "text": "Is KONG-456 in stock? And how many orders are pending?"}]
      }
    }
  }' | jq -r '(.result.artifacts[]?.parts[]?, .result.parts[]?) | .text? // empty'
```

The first call can take 10 to 20 seconds while the runtime starts. You should get an answer like:

```
KONG-456 is currently out of stock. There are 2 pending orders.
```

The wording varies from run to run, and Nova sometimes adds the restock date (`2026-12-15`). The facts don't vary: KONG-456 being out of stock and `2` pending orders exist only in the inventory API. Ask Nova the same question directly at `/v1`, without tools, and it tells you to check the retailer's website instead.

> **Checkpoint: one request crossed all three routes.** The answer says KONG-456 is out of stock and there are 2 pending orders.

## Follow the request

The agent's side, in its runtime logs. Look for `got a new Kong Identity token` and the tool calls:

```bash
aws logs tail "/aws/bedrock-agentcore/runtimes/$AGENTCORE_ID-DEFAULT" --since 5m --region us-west-2
```

Kong's side, in the data plane logs in CloudWatch:

```bash
aws logs tail /ecs/$PROJECT --region $AWS_REGION --since 5m --log-stream-name-prefix kong \
  | grep -E 'tools/call|POST /(a2a|v1|mcp)'
```

Within the same few seconds, look for:

1. your `POST /a2a`
2. the agent's first `POST /v1/chat/completions`: Nova asks for tools
3. `tools/call` for `check_inventory` and `list_orders`
4. a final `POST /v1/chat/completions`: Nova writes the answer

Because the gateway runs two tasks, the lines can be split between two log streams; `aws logs tail` shows both. `GET /mcp` lines with `405` are harmless: the MCP client checks for an optional event stream that Kong doesn't offer.

In Konnect, **AI** → **Observability** shows the new model requests and tokens a few minutes later. Those tokens were spent by the agent, not by you, and they're counted against the same Kong Identity client.

---

## Verify

- Asking the agent through `/a2a` returns an answer with the inventory API's facts: KONG-456 out of stock, `2` pending orders.
- Kong's logs show `/a2a`, `/v1` and `tools/call` requests for that one question.
- The Step 4 to 6 checks still pass: `/a2a`, `/mcp` and `/v1` still require a token.

`./scripts/verify.sh` accepts any agent answer on `/a2a`, so it works with the stub and with this agent.

## Common problems

- **The agent's log shows timeouts or connection errors to `kong-dp.<your domain>`.** The NLB still allows only your IP. Run the `AllowedIngressCidr=0.0.0.0/0` deploy at the top of this step.
- **The agent's log shows `AccessDeniedException` from `GetSecretValue`.** The runtime's role can't read the secret. Check that `additionalPolicies` in `agentcore.json` lists the policy ARN, then run `agentcore deploy` again. Check also that `AGENT_SECRET_ARN` is the secret's full ARN.
- **The answer says it couldn't check, or gives made-up numbers.** The agent didn't reach the tools. A `401` from `/mcp` in the agent's log means the secret holds the wrong client ID or secret. Fix it with the `put-secret-value` command. The agent reads the secret when it starts, so redeploy or wait for a new session.
- **The agent returns an error, and its log shows a `401` from `/v1`.** The same cause: the token request failed or used the wrong client. Check that `ISSUER_URL` in `agentcore.json` matches `echo $ISSUER_URL`.
- **`Model produced invalid sequence as part of ToolUse`.** That error comes from Nova on Bedrock, not from Kong. Nova fails on tool names with hyphens, which is why the tools are `check_inventory` and `list_orders`. The agent also sets `temperature` to 0, as AWS's [Nova tool-use troubleshooting guide](https://docs.aws.amazon.com/nova/latest/userguide/tools-troubleshooting.html) recommends.
- **Kong's log shows `/mcp` `tools/list` and one `/v1` call, but no `tools/call`.** The model answered without a tool, usually because of the error above.
- **`agentcore deploy` fails on dependencies.** The lockfile still has the Step 4 pins. Run `(cd app/agent && uv lock)` again, then deploy.
- **The `curl` prints nothing.** The response had a different shape. Run it without the `jq` filter to see the raw response, including any error.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-7-agent-with-model-and-tools).

## Tearing this step down

The secret and its policy are removed in [docs/teardown.md](docs/teardown.md), after the runtime that uses them. To go back to the Step 4 stub agent, repeat [Create the project](4-a2a-agentcore.md#create-the-project) from the `cp` command onward, then deploy. To close the gateway to the internet again, re-run the deploy at the top of this step with `AllowedIngressCidr=$(curl -s https://checkip.amazonaws.com)/32`.

[← Step 6](6-llm-gateway-bedrock.md) · **Step 7** · [Step 8 →](8-rate-limit.md)
