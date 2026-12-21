# Step 4: Put an AgentCore agent behind Kong's Agent (A2A) Gateway

[← Step 3](3-kong-identity.md) · **Step 4** · [Step 5 →](5-mcp-gateway.md)

## Why this step

Amazon Bedrock AgentCore is a strong place to *run* agents: a managed runtime, scaling and built-in inbound authentication. What it doesn't give you on its own is one shared front door that **other agents** can reach with a plain A2A call, whether they run inside AWS, in another cloud or on a laptop, with one set of policies, logs and metrics across all of them.

This step builds that front door. You deploy a small A2A agent to AgentCore, then publish it through Kong at `https://kong-dp.<your domain>/a2a`.

### How the two sides authenticate

| Hop | Who proves what | How |
|---|---|---|
| Caller → Kong | The caller is a known client | A Kong Identity token (Step 3), checked by Kong |
| Kong → AgentCore | Kong is allowed to invoke this runtime | **AWS SigV4**, signed by Kong with the Fargate **task role** (Step 2) |

The AgentCore runtime keeps its **default IAM inbound auth**, so it accepts only SigV4-signed calls from IAM principals allowed to invoke it. Callers never hold AWS credentials, and AgentCore never sees a third-party token. You audit who can reach the agent in IAM, as you would for any other AWS resource.

![A2A flow: client agents call Kong with a Kong Identity token; Kong validates it, then signs the call to Bedrock AgentCore with SigV4 using its ECS task role](images/step4-a2a/01-a2a-flow.svg)

## What it does, in plain English

1. **Runs a "hello world" A2A agent on your laptop** ([`code/a2a/server_1.py`](code/a2a/server_1.py)) and calls it, so you can see what A2A requests and responses look like.
2. **Deploys the same agent to AgentCore** with the AgentCore CLI, and calls it with SigV4-signed `awscurl`.
3. **Publishes it through Kong** ([`config/kongctl/04-a2a-agent.yaml`](config/kongctl/04-a2a-agent.yaml)): an **AI Agent** of type `a2a` with the `kong-identity-oidc` auth strategy and `upstream.auth.type: aws`.
4. **Calls it through Kong** without a token (Kong rejects it), with a token (the agent answers), and fetches its Agent Card, which Kong rewrites to point at the gateway.

## Before you start

- Steps 1 to 3 are complete. `AWS_REGION`, `AWS_DOMAIN`, `ISSUER_URL`, `CLIENT_ID`, `CLIENT_SECRET`, `KONG_IDENTITY_*`, `KONG_OIDC_CACHE_SALT`, `KONG_DP_CERT` and `KONGCTL_DEFAULT_KONNECT_PAT` are exported (`source $WORKDIR/env.sh` restores most of them).
- Python and [uv](https://docs.astral.sh/uv/), set up as described in [code/a2a/python-a2a-sdk-install.md](code/a2a/python-a2a-sdk-install.md).
- Node.js/npm for the [AgentCore CLI](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-get-started-cli.html), and [`awscurl`](https://pypi.org/project/awscurl/).
- AgentCore available in `us-west-2` for your account.

> **Tested versions.** The AgentCore part of this step was last run end to end with AgentCore CLI `1.1.0` and `a2a-sdk` `1.3.1`. The CLI changes quickly; if a command or file layout differs, check `agentcore <command> --help`.

---

## The A2A protocol in one paragraph

The [Agent2Agent (A2A) protocol](https://a2a-protocol.org/) is an open standard for agents to call each other. Each agent publishes an **Agent Card**, a JSON "business card" at `/.well-known/agent-card.json` listing its skills and endpoint. Other agents send it JSON-RPC messages (`SendMessage` in A2A 1.0, `message/send` in 0.3) and get back tasks, messages or artifacts. See the [A2A 1.0 specification](https://a2a-protocol.org/v1.0.0/specification/) and its [key concepts](https://a2a-protocol.org/v1.0.0/topics/key-concepts/).

## Run the agent locally

[`code/a2a/server_1.py`](code/a2a/server_1.py) is a minimal A2A agent with one skill. Whatever you send, it answers with an artifact whose text is `that's the response`. It speaks A2A 1.0 and keeps 0.3 compatibility on.

```bash
cd <path-to-this-repo>/code/a2a
uv run --with "a2a-sdk[all]" --with uvicorn python server_1.py
```

In another terminal, fetch its Agent Card, then send a message:

```bash
curl -s http://127.0.0.1:9000/.well-known/agent-card.json | jq '{name, skills: [.skills[].name]}'

curl -s -X POST http://127.0.0.1:9000 \
  -H "A2A-Version: 1.0" \
  --json '{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{"messageId":"msg-001","role":"ROLE_USER","parts":[{"text":"How much is 100 USD in EUR?"}]}}}' | jq
```

The result is a task in state `TASK_STATE_COMPLETED` with one artifact whose text is `that's the response`.

> **Checkpoint: the agent works locally.** Stop `server_1.py` with `Ctrl+C`. The optional [A2A Inspector](https://github.com/a2aproject/a2a-inspector) is a UI for exploring A2A agents.

## Deploy it to Amazon Bedrock AgentCore

### Create the project

```bash
npm install -g @aws/agentcore
agentcore --version
```

Create the project from the A2A Python template, **outside this repo** (for example in `$WORKDIR`):

```bash
cd $WORKDIR
agentcore create --name agentcorekong --template a2a-python-strands --region us-west-2
cd agentcorekong
cp <path-to-this-repo>/code/a2a/server_1.py app/agent/
```

The template pins `a2a-sdk ~= 0.3` and pulls in Strands, which this agent doesn't use. `server_1.py` needs the 1.x SDK, so replace `pyproject.toml`:

```bash
cat > app/agent/pyproject.toml << 'EOF'
[build-system]
requires = ["hatchling ~= 1.27.0"]
build-backend = "hatchling.build"

[project]
name = "agent"
version = "0.1.0"
description = "A2A hello world agent for the Kong guide"
readme = "README.md"
requires-python = ">=3.10"
dependencies = [
    "a2a-sdk[all]",
    "uvicorn",
    "aws-opentelemetry-distro",
    "bedrock-agentcore",
    "botocore[crt]",
]

[tool.hatch.build.targets.wheel]
packages = ["."]
EOF
```

Point the runtime at `server_1.py`, and remove the template's memory store, which this agent doesn't use and which would be billed:

```bash
jq '.memories = [] | .runtimes[0].entrypoint = "server_1.py"' agentcore/agentcore.json > agentcore/ac.tmp \
  && mv agentcore/ac.tmp agentcore/agentcore.json
jq '.runtimes[0] | {name, entrypoint, protocol}' agentcore/agentcore.json
```

You should see `"name": "agent"`, `"entrypoint": "server_1.py"` and `"protocol": "A2A"`. There's no `authorizerType`: the runtime uses AgentCore's default IAM (SigV4) inbound auth, which is what Kong will use.

### Deploy

```bash
agentcore deploy --region us-west-2
```

The first deploy bootstraps CDK in the account if needed and takes 5 to 10 minutes. It ends with `Deploy to AWS Complete`. If it can't find credentials from an `aws login` session, export them first: `eval "$(aws configure export-credentials --format env)"`.

Build the runtime's invocation URL from its ARN. The CLI doesn't print it:

```bash
export AGENTCORE_ARN=$(agentcore status --json | jq -r '.resources[] | select(.name=="agent") | .arn')
export AGENTCORE_ID="${AGENTCORE_ARN##*/}"
export AGENTCORE_URL="https://bedrock-agentcore.us-west-2.amazonaws.com/runtimes/$(jq -rn --arg a "$AGENTCORE_ARN" '$a|@uri')/invocations"
echo $AGENTCORE_URL

aws bedrock-agentcore-control get-agent-runtime --agent-runtime-id $AGENTCORE_ID \
  --region us-west-2 --query status --output text
```

The last command should print `READY`. Save the URL for later steps:

```bash
echo "export AGENTCORE_URL='$AGENTCORE_URL' AGENTCORE_ID=$AGENTCORE_ID" >> $WORKDIR/env.sh
```

### Call it with SigV4

`awscurl` signs with your own AWS credentials, the same way Kong will sign with its task role:

```bash
awscurl --service bedrock-agentcore --region us-west-2 \
  "$AGENTCORE_URL/.well-known/agent-card.json" | jq '{name, url: .supportedInterfaces[0].url}'

awscurl -X POST "$AGENTCORE_URL" --service bedrock-agentcore --region us-west-2 \
  -H "Content-Type: application/json" -H "A2A-Version: 1.0" \
  -d '{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{"messageId":"msg-001","role":"ROLE_USER","parts":[{"text":"hi"}]}}}' | jq
```

And without a signature:

```bash
curl -s -X POST "$AGENTCORE_URL" --json '{}'
```

The signed call returns the `that's the response` artifact. The unsigned one returns `Missing Authentication Token`. Only IAM principals can invoke this runtime.

> **Checkpoint: the agent works on AgentCore.** Follow its logs with `aws logs tail /aws/bedrock-agentcore/runtimes/$AGENTCORE_ID-DEFAULT --follow --region us-west-2`. A Python traceback there usually means a dependency problem; check `pyproject.toml`.

## Publish it through Kong

[`config/kongctl/04-a2a-agent.yaml`](config/kongctl/04-a2a-agent.yaml) declares one **AI Agent**:

```yaml
ai_gateway_agents:
  - ref: agentcore-hello
    ai_gateway: !ref kong-aws-ai
    name: agentcore-hello
    type: a2a
    access:
      auth_strategies:
        - !ref kong-identity-oidc           # Step 3: a Kong Identity token is required
    config:
      url: !env AGENTCORE_URL               # the runtime's invocation URL
      route:
        paths: [/a2a]
        strip_path: true
      upstream:
        auth:
          type: aws                         # Kong signs with SigV4...
          region: us-west-2                 # ...using the default credential chain = the ECS task role
```

`upstream.auth` has no keys on purpose. Kong uses the AWS default credential chain, which on Fargate resolves to the task role from Step 2. That role may call `bedrock-agentcore:InvokeAgentRuntime` on runtimes in this account, and nothing else on AgentCore.

The EKS version of this guide tested this pattern end to end on Kong AI Gateway 2.3.1, where the same chain reads EKS Pod Identity credentials.

Apply it with the files from earlier steps (they don't change):

```bash
cd <path-to-this-repo>
kongctl apply -f config/kongctl/02-ai-gateway.yaml \
              -f config/kongctl/03b-auth-strategy.yaml \
              -f config/kongctl/04-a2a-agent.yaml --auto-approve
```

Konnect pushes the change to both Fargate tasks within a few seconds.

## Call the agent through Kong

**Without a token**, Kong rejects the call before anything reaches AWS:

```bash
curl -si -X POST https://kong-dp.$AWS_DOMAIN/a2a \
  --json '{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{"messageId":"m1","role":"ROLE_USER","parts":[{"text":"hi"}]}}}' | head -5
```

You should see `HTTP/1.1 401 Unauthorized`.

**With a token**, the agent answers:

```bash
export TOKEN=$(curl -s -X POST "$ISSUER_URL/oauth/token" \
  -d grant_type=client_credentials -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET \
  -d scope=ai-gateway | jq -r .access_token)

curl -s -X POST https://kong-dp.$AWS_DOMAIN/a2a \
  -H "Authorization: Bearer $TOKEN" -H "A2A-Version: 1.0" \
  --json '{"jsonrpc":"2.0","id":"1","method":"SendMessage","params":{"message":{"messageId":"m1","role":"ROLE_USER","parts":[{"text":"hi"}]}}}' | jq
```

The result carries the same `that's the response` artifact as the signed `awscurl` call. The caller used only an OAuth2 token. Kong added the SigV4 signature.

**The Agent Card through Kong:**

```bash
curl -s https://kong-dp.$AWS_DOMAIN/a2a/.well-known/agent-card.json \
  -H "Authorization: Bearer $TOKEN" | jq '{name, interfaces: .supportedInterfaces}'
```

AI Gateway rewrites the card's URLs to the gateway address, so an agent that discovers this card keeps talking to `https://kong-dp.<your domain>/a2a` and never learns the AgentCore URL.

**See both sides of the call.** Run the token call again while tailing the AgentCore logs (`aws logs tail /aws/bedrock-agentcore/runtimes/$AGENTCORE_ID-DEFAULT --since 5m --region us-west-2`). In Konnect, open **AI Gateway** → `kong-aws-ai` → **Analytics** to see the A2A request attributed to the `demo-agent` consumer.

> **Checkpoint: the agent works through Kong.** No token: `401` from Kong. With a token: the agent's artifact. The caller has no AWS credentials, and AgentCore still accepts only IAM-signed calls.

In Konnect, the agent appears under **AI** → **Agents**:

![Konnect Agents list showing AgentCore Hello World Agent (agentcore-hello), type A2A, route path /a2a](images/step4-a2a/02-konnect-agents.png)
*The agent in Konnect (captured on the EKS version of this guide; the entity is the same).*

This agent is a stub: it always answers `that's the response`. [Step 7](7-agent-model-tools.md) replaces it with a real agent that calls the model and the tools through Kong, on the same runtime and the same `/a2a` route.

## A second agent: talk to it from Python

[`code/a2a/client_1.py`](code/a2a/client_1.py) is a small A2A client that does what another agent would do. It gets a token from Kong Identity, discovers the Agent Card through Kong and sends messages:

```bash
cd <path-to-this-repo>/code/a2a
uv run --with httpx python client_1.py
```

It reads `AWS_DOMAIN`, `ISSUER_URL`, `CLIENT_ID` and `CLIENT_SECRET` from the environment. Type a message, or `quit` to exit.

---

## Verify

- `curl` to `https://kong-dp.<your domain>/a2a` **without** a token returns `401`.
- The same call **with** a Kong Identity token returns the `that's the response` artifact.
- A direct, unsigned `curl` to `$AGENTCORE_URL` returns `Missing Authentication Token`.

Together these prove the chain: Kong on Fargate checked the token, signed the call with its IAM task role, and AgentCore accepted only the signed call.

## Common problems

- **The call through Kong returns `403` with an AWS message such as `not authorized to perform: bedrock-agentcore:InvokeAgentRuntime`.** Kong signed with a role that isn't allowed. Check the task role's policy in the Step 2 stack. If the message names a different role or no role at all, Kong didn't pick up the task role from the credential chain. See [docs/known-issues.md](docs/known-issues.md) for the fallback (`assume_role_arn`).
- **The call through Kong returns `Missing Authentication Token` or `InvalidSignatureException`.** Kong reached AgentCore without a valid SigV4 signature. Check that `upstream.auth.region` matches the runtime's region, and that `AGENTCORE_URL` was set when you applied.
- **The call through Kong returns `401` even with a token.** The token expired (15 minutes), or Step 3's consumer mapping doesn't match. Check that `KONG_IDENTITY_CLIENT_ID` equals the token's `client_id`.
- **The runtime crashes with `No module named 'a2a.helpers'`.** The template's `a2a-sdk` 0.3 pin wasn't replaced. Replace `pyproject.toml` as shown.
- **`agentcore create` says `--defaults` is unknown.** Current CLI versions use `--template` (`agentcore create --help`).
- **`awscurl` returns `403`.** Your local AWS credentials aren't set, or aren't allowed to invoke the runtime.
- **Kong returns `404` "no Route matched".** The configuration hasn't reached the data plane, or the `apply` failed. Re-run it and check its output.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-4-a2a-and-agentcore).

## Tearing this step down

From the `agentcorekong` project folder: `agentcore remove all -y`, then `agentcore deploy --region us-west-2` to apply the removal. The CDK bootstrap stack (`CDKToolkit`) stays in the account. Delete it only if nothing else uses CDK there. The Kong side is removed with the rest of the configuration in [docs/teardown.md](docs/teardown.md).

[← Step 3](3-kong-identity.md) · **Step 4** · [Step 5 →](5-mcp-gateway.md)
