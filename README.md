# Kong AI Gateway on AWS: LLM, MCP and Agent (A2A) Gateways with Amazon ECS, Bedrock and AgentCore

You're probably already building GenAI on AWS with Bedrock models, AgentCore-hosted agents and IAM. As more teams and agents come online, every model call, tool call and agent-to-agent call needs the same things: to know who's calling, limits, logging and one place to change policy.

This guide deploys **Kong AI Gateway 2.4** inside your AWS account as that shared front door. It runs on **Amazon ECS with AWS Fargate**, behind a Network Load Balancer with an ACM certificate. Kong calls Bedrock and AgentCore with an **IAM task role**, so no app or agent ever holds AWS credentials. **Kong Konnect** manages the configuration, declared in **kongctl** files. Kong adds a consistent identity, policy and visibility layer on top of the AWS services you already use, and replaces none of them.

> **Other versions of this guide.**
> - **Kong AI Gateway 2.x on Amazon EKS**, with the Kong Operator: the [`ai-gateway-v2`](../../tree/ai-gateway-v2) branch. This Fargate version uses the same Kong entities, names and agent, and takes its tested choices from it: introspection auth, Nova Micro, underscore tool names and the Step 7 agent.
> - **Kong Gateway 3.14 AI plugins on Amazon EKS**: this repo's history, at commit `e5c8542`.

## Contents

1. [Why Kong, if I already have AWS?](#why-kong-if-i-already-have-aws)
2. [Architecture](#architecture)
3. [What you'll build](#what-youll-build)
4. [Who this is for](#who-this-is-for)
5. [Prerequisites](#prerequisites)
6. [Steps](#steps)
7. [Test and demo](#test-and-demo)
8. [Clean up](#clean-up)
9. [Repo layout](#repo-layout)
10. [Next steps and further reading](#next-steps-and-further-reading)

## Why Kong, if I already have AWS?

It's a fair question. AWS already gives you:

- models (Bedrock) and safety filters (Guardrails)
- an agent runtime and a tool gateway (AgentCore)
- identity (IAM, Cognito) and API management (API Gateway)
- edge protection (WAF), logs and metrics (CloudWatch) and secrets (Secrets Manager)

Kong doesn't replace any of these.

Kong becomes useful once you have **more than one kind of AI traffic, more than one team, or more than one provider**. Then you want one place to apply the same identity, limits and logging to LLM calls, MCP tool calls and agent-to-agent calls, whether they go to Bedrock or somewhere else.

| AWS service you already use | What Kong adds on top |
|---|---|
| **Amazon Bedrock** | One OpenAI-compatible endpoint across Bedrock and non-AWS providers. Per-team routing, fallback and load balancing between models. No app needs Bedrock permissions (Step 6). |
| **Bedrock Guardrails** | Your existing guardrail, applied at the gateway to every prompt and response, for every app, with no code changes. It covers non-Bedrock models on the same gateway too (Step 6). |
| **Bedrock AgentCore** | One A2A front door for agents on AgentCore *and* outside it. Callers show a Kong Identity token. Kong checks it, then signs the call with SigV4, so AgentCore keeps IAM-only auth (Step 4). |
| **IAM** | Kong gets AWS access only through an ECS task role you scope and audit. Consumer-level identity (OAuth2, OIDC, API keys) applies on top for the humans and agents calling Kong (Step 3). |
| **API Gateway / WAF** | AI-aware policies on top of request throttling: limits counted in **tokens or dollars** per consumer or group, and prompt-level guards. |
| **CloudWatch / X-Ray** | AI-specific analytics (tokens, cost, model, latency per consumer) for LLM, MCP and A2A traffic in Konnect. Also as OpenTelemetry GenAI traces in X-Ray and metrics in CloudWatch, next to the rest of your AWS telemetry (Step 9). |

The full, even-handed comparison, including when you **don't** need Kong, is in [docs/why-kong-on-aws.md](docs/why-kong-on-aws.md).

![Side-by-side diagram: an AWS-only GenAI stack where each app integrates separately with Bedrock, AgentCore and tools, versus the same AWS services with a Kong AI Gateway data plane on ECS Fargate in front](images/architecture/10-aws-only-vs-aws-plus-kong.svg)
*Left: each app wires itself to each AWS service. Right: the same AWS services, with Kong in front applying shared policy.*

## Architecture

![Reference architecture: apps and agents call an NLB with a Kong Identity token; Route 53 and ACM provide the name and TLS; Kong AI Gateway 2.4 runs as two ECS Fargate tasks in private subnets across two AZs with an inventory-api sidecar; the task role signs calls to Amazon Bedrock, Bedrock Guardrails and Bedrock AgentCore Runtime; Secrets Manager supplies the data plane certificate; Konnect hosts the AI Gateway control plane, Kong Identity and analytics](images/architecture/01-reference-architecture.svg)
*The reference architecture this guide deploys.*

Kong is split into two halves:

- The **control plane** is a **Konnect AI Gateway**, run by Kong. It's where you declare models, agents, MCP servers, auth strategies and policies.
- The **data plane** is the `kong/kong-ai-gateway` container, running as Fargate tasks in your VPC. It's where traffic flows.

The data plane connects out to Konnect to fetch configuration and send telemetry. Your prompts, responses, tool calls and agent messages stay in your VPC.

### Follow one request through the system

This is the path an A2A call takes once you've finished Step 4. LLM and MCP calls follow the same path and differ only in the entity and the upstream.

![Life of a request: client, Route 53, NLB with ACM TLS, Kong AI Gateway task on Fargate checking the token and running policies, SigV4 with the ECS task role, AgentCore or Bedrock, response back, with Konnect receiving telemetry and CloudWatch receiving AgentCore logs](images/architecture/11-life-of-a-request.svg)
*One request, end to end.*

1. **The client gets a token and calls the gateway.** An app or agent gets a 15-minute token from Kong Identity (Step 3), then calls `https://kong-dp.<your domain>/a2a`. Route 53 answers with the NLB's address.
2. **The NLB terminates TLS** with your ACM certificate (TLS 1.3 policy) and forwards to a Kong task in a private subnet.
3. **Kong checks the caller.** The `kong-identity-oidc` auth strategy validates the token and maps it to an AI Consumer. A missing or bad token gets `401` here, and nothing reaches AWS.
4. **Kong runs the entity's policies and signs the upstream call.** For `/a2a` that's the AI Agent, which signs the call to AgentCore with **SigV4 using the ECS task role**. For `/v1` it's the AI Model, which runs the Bedrock Guardrail and the token limit, then signs the call to Bedrock the same way.
5. **The AWS service does the work.** AgentCore runs the agent, which accepts only IAM-signed calls. Bedrock runs the model.
6. **The response comes back the same way**, through Kong and the NLB.
7. **Everyone gets the logs they need.** Kong sends analytics to Konnect, and AgentCore and Kong write logs to CloudWatch.

Deeper dives:
- [All three flows, one gateway](docs/concepts/all-flows.md): LLM, MCP and A2A on one data plane, with one identity.
- [Kong AI Gateway and Amazon Bedrock AgentCore](docs/concepts/kong-ai-gateway-and-agentcore.md): who does what, and why SigV4.
- [The LLM Gateway flow](docs/concepts/llm-gateway-flow.md): one model call, step by step.
- [Solution overview](docs/solution-overview.md): summary, features, use cases and architecture steps.

## What you'll build

When you finish Steps 1 to 8 (and the optional Step 9) you'll have:

- A **VPC** with public and private subnets in two Availability Zones, an **ECS cluster** and a wildcard **ACM certificate**, from one CloudFormation stack.
- **Kong AI Gateway 2.4.1** running as two **Fargate tasks**, connected to a **Konnect AI Gateway** named `kong-aws-ai`, with:
  - an **IAM task role** as its only AWS identity
  - its data plane certificate in **Secrets Manager**
  - a public HTTPS endpoint, `kong-dp.<your domain>`
- **Kong Identity** issuing short-lived client-credentials tokens, and an auth strategy that makes every endpoint require one (Step 3).
- An **A2A agent on Bedrock AgentCore**, with IAM-only inbound auth, reachable through Kong at `/a2a` with a token (Step 4).
- An **MCP server** at `/mcp` that turns a REST API into two MCP tools (Step 5).
- An **OpenAI-compatible LLM endpoint** at `/v1`, backed by Amazon Nova Micro on Bedrock, with a **Bedrock Guardrail** and a **token rate limit** (Step 6).
- A real **agent on AgentCore** that answers inventory questions by calling the **model and the MCP tools through Kong**, with its Kong Identity secret in **Secrets Manager** (Step 7).
- A **request rate limit** on the agent, so one caller can't fan out into unlimited model and tool calls (Step 8).
- Optionally, Kong's **GenAI traces in AWS X-Ray** and **token, latency, A2A and MCP metrics in CloudWatch**, with a ready-made dashboard, through an ADOT collector sidecar (Step 9).

All Kong configuration lives in seven kongctl files under [`config/kongctl/`](config/kongctl/). Each step adds to it without removing anything.

**Cost while it runs.** The main ongoing costs are the NAT gateway, the NLB, two small Fargate tasks (1 vCPU, 2 GB) and the AgentCore runtime when it's invoked, plus Bedrock tokens for what you send. Run [Clean up](#clean-up) when you're done.

## Who this is for

You don't need container or Kubernetes expertise. Every command is copy-paste, and the step docs explain what each one does. You do need to be comfortable running AWS CLI commands in a terminal.

| You are… | Read this first | Then |
|---|---|---|
| **Cloud architect** | [Why Kong on AWS](docs/why-kong-on-aws.md), [Architecture](#architecture) | [docs/concepts/](docs/concepts/) |
| **Security lead** | [Step 2's task role](2-ai-gateway-on-fargate.md#what-it-does-in-plain-english), [Step 3](3-kong-identity.md) and [Step 4's auth table](4-a2a-agentcore.md#how-the-two-sides-authenticate) | [Known issues: security](docs/known-issues.md#security-and-privacy) |
| **FinOps / IT lead** | [What you'll build](#what-youll-build) (cost), [Step 6's token limit](6-llm-gateway-bedrock.md#see-the-token-limit) | [Clean up](#clean-up) |
| **Platform engineer** | [Prerequisites](#prerequisites), then Steps 1 to 8 in order | [docs/troubleshooting.md](docs/troubleshooting.md) |
| **Presenting at an event** | [docs/demo.md](docs/demo.md) | [Known issues: verify on the first live run](docs/known-issues.md#verify-on-the-first-live-run) |

Terms like MCP, A2A, data plane, task role and SigV4 are defined in the [glossary](docs/glossary.md).

## Prerequisites

### Accounts

- **AWS account** with permission to create VPCs, ECS clusters, IAM roles, CloudFormation stacks, Route 53 records, ACM certificates, Secrets Manager secrets, Bedrock guardrails and Bedrock AgentCore runtimes in `us-west-2`. Route 53 Domains uses `us-east-1`. The AgentCore CLI deploys with CDK and bootstraps it on first use.
- **Kong Konnect account.** Subscribe to [Kong Konnect on the AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-77nhc3l2cn5im). You'll create a **Personal Access Token** in Step 2. The guide uses the Konnect **US** region.
- **Amazon Bedrock** model access in `us-west-2`. The guide uses Amazon Nova Micro, which needs no extra sign-up.

### Tools

| Tool | What it's for in this guide | Used in |
|---|---|---|
| [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/cli-chap-getting-started.html) | CloudFormation, Route 53, Secrets Manager, Bedrock, AgentCore | All steps |
| [kongctl](https://developer.konghq.com/kongctl/) **1.33+** | Declares the AI Gateway, Kong Identity, agent, MCP server, model and policies in Konnect | Steps 2–6 |
| [curl](https://curl.se/) 7.82+ | Calls the gateway (`--json`) | All |
| [jq](https://jqlang.org/) | Extracts values from JSON output | All |
| [openssl](https://www.openssl.org/) | Generates the data plane certificate | Step 2 |
| [jwt-cli](https://github.com/mike-engel/jwt-cli) | Decodes access tokens (optional) | Steps 3, demo |
| Python + [uv](https://docs.astral.sh/uv/) | Runs the sample agents ([setup](code/a2a/python-a2a-sdk-install.md)) and locks the Step 7 agent's dependencies | Steps 4, 6, 7 |
| npm + [AgentCore CLI](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-get-started-cli.html) | Creates and deploys the AgentCore agent (tested with 1.1.0) | Steps 4, 7 |
| [awscurl](https://pypi.org/project/awscurl/) | Sends SigV4-signed requests straight to AgentCore | Step 4 |

No `kubectl`, `eksctl`, `helm` or decK needed.

### Check your setup

Run these before Step 1. Each takes seconds, and each catches a problem that would otherwise stop a later step halfway through.

**1. Confirm the tools are installed.** Every command should print a version. `command not found` means that tool still needs installing.

```bash
aws --version
kongctl version
curl --version | head -1
jq --version
openssl version
uv --version
agentcore --version
command -v awscurl
jwt --version     # optional
```

**2. Sign in to AWS.** Pick the option that matches where your credentials come from. CloudFormation stacks take several minutes, so it matters whether your credentials can refresh themselves while a command runs.

| Your credentials come from | Refresh during long commands? | Use for this guide? |
|---|---|---|
| **A.** Signing in to the AWS console from the CLI (`aws login`) | Yes | Recommended |
| **B.** IAM Identity Center (SSO): `aws sso login --profile <YOUR_PROFILE>`, then `export AWS_PROFILE=<YOUR_PROFILE>` | Yes, until the SSO session ends | Yes |
| **C.** CloudShell, or an EC2 instance with an attached role | Yes | Yes |
| **D.** Long-term IAM user keys (`aws configure`) | They don't expire | Works, but less secure |
| **E.** Keys pasted from somewhere else (`export AWS_ACCESS_KEY_ID=...`) | No: they stop working when they expire, often after an hour | Avoid |

> **Keys in your shell win over everything else.** If `AWS_ACCESS_KEY_ID` is set, the AWS CLI uses it instead of your `aws login` or SSO session, even after it expires. Check with `env | grep '^AWS_'`. With options A to C, clear them: `unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN`.

**3. Confirm the sign-in worked, and set the defaults the steps assume.**

```bash
aws sts get-caller-identity
export AWS_REGION=us-west-2 AWS_PAGER=""
```

`login session has expired` or `Token has expired` means you need to sign in again. Sessions expire, so expect to do this partway through the guide.

**4. Confirm the account can use the AWS services this guide needs.**

```bash
aws ecs list-clusters --region us-west-2
aws bedrock-runtime converse --region us-west-2 --model-id us.amazon.nova-micro-v1:0 \
  --messages '[{"role":"user","content":[{"text":"Say hi in five words"}]}]' \
  --query 'output.message.content[0].text' --output text
aws bedrock-agentcore-control list-agent-runtimes --region us-west-2 --query 'length(agentRuntimes)'
```

An empty list or a number is fine. `AccessDeniedException` means your role can't use that service, or that Nova Micro isn't enabled for the account in `us-west-2`.

**5. Optional: if you already have a Konnect Personal Access Token,** check that it works:

```bash
export KONGCTL_DEFAULT_KONNECT_PAT=<YOUR_PAT>
kongctl get ai-gateways
```

An empty list is fine. `unauthorized` means the token is wrong or expired. You'll create one in Step 2 otherwise.

> **kongctl wrappers.** Some company setups wrap kongctl and take the token from a pinned profile, ignoring the environment variable. If `kongctl get ai-gateways` shows a different organization's gateways, point the profile at the organization you'll use for this guide.

## Steps

Each step below gives the **why**, a plain-English summary and a **Verify** check. To run a step, open its **full doc**: it has every command in order, with expected output and background.

Run everything from the root of this repo, in **one terminal session**. From Step 3 on, your variables are saved to `$WORKDIR/env.sh`, so a new terminal can `source` it.

### Step 1: Build the AWS foundation

**Full doc:** [1-aws-foundation.md](1-aws-foundation.md)

**Why.** Kong runs in your own AWS account, so AI traffic stays on infrastructure you control and IAM governs it.

**What it does.** Registers or reuses a Route 53 domain, then deploys one CloudFormation stack:

- a VPC with public and private subnets in two AZs, and a NAT gateway
- an ECS cluster
- a wildcard ACM certificate, validated through Route 53 automatically

**Verify.** The certificate is `ISSUED` and the cluster is `ACTIVE`.

### Step 2: Run Kong AI Gateway on Fargate, managed from Konnect

**Full doc:** [2-ai-gateway-on-fargate.md](2-ai-gateway-on-fargate.md)

**Why.** This is where Kong and AWS meet. The data plane runs as Fargate tasks with an IAM task role, its only AWS identity. Konnect manages it, but never sits in the request path.

**What it does.**

- Creates the `kong-aws-ai` AI Gateway in Konnect with kongctl, and registers a data plane certificate whose key goes to Secrets Manager.
- Deploys a second stack with two Kong tasks across two AZs, the task role, an NLB (TLS 1.3) and the `kong-dp.<your domain>` record.

**Verify.** Konnect lists two connected nodes, and `curl https://kong-dp.<your domain>` returns Kong's `404` "no Route matched".

### Step 3: One token issuer for every agent, with Kong Identity

**Full doc:** [3-kong-identity.md](3-kong-identity.md)

**Why.** Agents calling models, tools and other agents need short-lived tokens that the gateway checks, so every caller is known and limited. This guide sets up identity *before* publishing anything, so no endpoint is ever open.

**What it does.** Declares a Kong Identity authorization server, scope, claim and client in kongctl, and gets a token the way an agent would. Then it adds an `openid-connect` **auth strategy** that validates those tokens, and maps the client to an AI Consumer.

**Verify.** A decoded token shows your issuer, the `kong-aws-ai-gateway` audience and your client ID, and Konnect lists the `kong-identity-oidc` strategy.

### Step 4: Put an AgentCore agent behind Kong's Agent (A2A) Gateway

**Full doc:** [4-a2a-agentcore.md](4-a2a-agentcore.md)

**Why.** AgentCore runs agents. Kong gives every other agent, inside AWS or not, one A2A endpoint with consistent identity, policy and analytics, without handing out AWS credentials.

**What it does.** Runs a hello-world A2A agent locally, then deploys it to AgentCore with **default IAM inbound auth**. It then publishes the agent through Kong at `/a2a` as an **AI Agent** that requires a Kong Identity token and **signs the call with SigV4** using the task role.

**Verify.** Without a token: `401` from Kong. With a token: the agent's `that's the response` artifact. A direct unsigned call to AgentCore: `Missing Authentication Token`.

### Step 5: Turn a REST API into MCP tools with Kong's MCP Gateway

**Full doc:** [5-mcp-gateway.md](5-mcp-gateway.md)

**Why.** Agents call tools over MCP. Routing those calls through Kong gives tool access the same identity, limits and analytics as model and agent traffic, with no MCP server to write.

**What it does.** Publishes an **AI MCP Server** (`conversion-listener`) at `/mcp` that turns two REST endpoints of the `inventory-api` sidecar into the tools `check_inventory` and `list_orders`. Sessions are encrypted into the session ID, so any task can serve any call.

**Verify.** `tools/list` returns both tools, `tools/call` for `KONG-123` returns `"in_stock": 42` from the inventory API, and calls without a token get `401`.

### Step 6: Put Amazon Bedrock behind Kong's LLM Gateway, with Guardrails and token limits

**Full doc:** [6-llm-gateway-bedrock.md](6-llm-gateway-bedrock.md)

**Why.** Model calls are most of the traffic. One OpenAI-compatible endpoint, signed with the task role, means no app needs Bedrock permissions. A guardrail and token limits applied at the gateway cover every app.

**What it does.**

- Creates a Bedrock Guardrail (denied topic, prompt-attack filter, email masking).
- Publishes a Bedrock model as the **AI Model** `nova-micro` at `/v1`, with the `ai-aws-guardrails` and `ai-rate-limiting-advanced` policies.
- Calls it with `curl` and the OpenAI Python SDK.

**Verify.** A chat completion returns a Bedrock answer, an investment-advice prompt is blocked at the gateway, and repeated calls hit `429`.

### Step 7: Connect the agent to the model and tools

**Full doc:** [7-agent-model-tools.md](7-agent-model-tools.md)

**Why.** Real agents call a model, the model asks for tools, and the agent calls them. This step makes the agent do that, with **every hop through Kong**, under the same token check, analytics and policies.

**What it does.**

- Widens the gateway's ingress so AgentCore can reach it. Every endpoint still needs a token.
- Replaces the stub with a **Strands agent** on AgentCore that calls `nova-micro` at `/v1` and the inventory tools at `/mcp`, both through Kong. The agent reads its Kong Identity client secret from **Secrets Manager** with its own IAM role.

The agent and its dependencies are the ones the EKS version of this guide tested end to end.

**Verify.** Asked "Is KONG-456 in stock? And how many orders are pending?" through `/a2a`, the agent answers with the inventory API's facts: out of stock, 2 pending orders. Kong's logs show `/a2a`, `/v1` and `tools/call` for that one question.

### Step 8: Rate limit the agent

**Full doc:** [8-rate-limit.md](8-rate-limit.md)

**Why.** One agent call fans out into several model and tool calls. A request limit at the gateway stops a runaway caller before it reaches AgentCore or Bedrock, without touching agent code.

**What it does.** Adds a `rate-limiting` AI Policy, 3 requests a minute per caller, that applies only to `/a2a` through a CEL condition. Step 6's token limit on the model stays in place.

**Verify.** Within 10 quick calls, `/a2a` returns `429 Too Many Requests` from Kong, while `/v1` and `/mcp` keep working.

### Step 9 (optional): See Kong's AI traffic in AWS X-Ray and CloudWatch

**Full doc:** [9-observability.md](9-observability.md)

**Why.** Your operations team works in CloudWatch. This step puts Kong's AI telemetry next to the AgentCore, ECS and NLB data they already watch.

**What it does.**

- Re-deploys Step 2's stack with `EnableObservability=true`. That adds an **ADOT collector** sidecar, Kong request tracing, a narrowly scoped X-Ray and CloudWatch permission, and a **CloudWatch dashboard**.
- Applies one global **OpenTelemetry AI Policy**, so every model, MCP and A2A call exports GenAI spans and metrics.

**Verify.** X-Ray lists traces for `/v1`, `/mcp` and `/a2a`. CloudWatch lists `gen_ai.*` and `kong.gen_ai.*` metrics in the `KongAIGateway` namespace, and the dashboard shows them.

## Test and demo

From Step 6 on, [`scripts/verify.sh`](scripts/verify.sh) checks the whole setup in one command:

- the gateway answers
- all three endpoints reject calls without a token
- the agent answers, and its card points at the gateway
- the MCP tools list and run
- Bedrock answers through Kong
- the guardrail blocks

```bash
source $HOME/kong-aws-guide/env.sh
./scripts/verify.sh
```

Add `CHECK_RATE_LIMIT=1` after Step 8 to check the limit, and `CHECK_OTEL=1` after Step 9 to check X-Ray and CloudWatch. For a demo, [`scripts/traffic.sh`](scripts/traffic.sh) sends a steady mix of accepted, rejected and rate-limited calls, so the Konnect and CloudWatch dashboards have something to show. [docs/demo.md](docs/demo.md) explains each check, and gives a **8-minute demo script** with a pre-event checklist and fallbacks. To check the kongctl files without Konnect access (for example after a kongctl upgrade), run [`scripts/validate-config.sh`](scripts/validate-config.sh).

## Clean up

[docs/teardown.md](docs/teardown.md) removes everything, in a safe order:

1. the Bedrock guardrail
2. the AgentCore runtime, then the Step 7 agent's secret and IAM policy
3. all Konnect configuration, with one `kongctl delete`
4. the gateway stack and its secret
5. the foundation stack
6. optionally, the domain and the local files

The NAT gateway, NLB and Fargate tasks are the main ongoing costs. Deleting the two stacks stops them.

## Repo layout

```
├── README.md                          # this walkthrough
├── 1-aws-foundation.md                # Step 1: domain, then VPC + ECS cluster + ACM (CloudFormation)
├── 2-ai-gateway-on-fargate.md         # Step 2: Konnect AI Gateway, DP certificate, Fargate service, NLB, DNS
├── 3-kong-identity.md                 # Step 3: Kong Identity issuer + auth strategy + consumer
├── 4-a2a-agentcore.md                 # Step 4: agent on AgentCore (IAM) behind Kong's Agent Gateway (SigV4)
├── 5-mcp-gateway.md                   # Step 5: REST API as MCP tools
├── 6-llm-gateway-bedrock.md           # Step 6: Bedrock behind the LLM Gateway, Guardrails, token limits
├── 7-agent-model-tools.md             # Step 7: Strands agent on AgentCore using the model and tools through Kong
├── 8-rate-limit.md                    # Step 8: request rate limit on the agent
├── 9-observability.md                 # Step 9 (optional): OpenTelemetry → ADOT → X-Ray + CloudWatch dashboard
├── infra/
│   ├── 01-foundation.yaml             # CloudFormation: VPC, NAT, ECS cluster, ACM certificate
│   └── 02-ai-gateway-fargate.yaml     # CloudFormation: task roles, NLB, Fargate service (Kong + inventory API), Route 53 alias,
│                                      #   optional ADOT sidecar + CloudWatch dashboard (Step 9)
├── config/kongctl/                    # Kong configuration, applied in order
│   ├── 02-ai-gateway.yaml             # AI Gateway + data plane certificate
│   ├── 03a-kong-identity.yaml         # Kong Identity auth server, scope, claim, client
│   ├── 03b-auth-strategy.yaml         # openid-connect auth strategy + AI Consumer
│   ├── 04-a2a-agent.yaml              # AI Agent → AgentCore, SigV4
│   ├── 05-mcp-server.yaml             # AI MCP Server, REST → MCP tools
│   ├── 06-llm-bedrock.yaml            # Bedrock provider, AI Model, Guardrails + token-limit policies
│   ├── 08-rate-limit.yaml             # request rate limit on /a2a (conditional global policy)
│   └── 09-observability.yaml          # global OpenTelemetry policy → ADOT sidecar (Step 9)
├── code/a2a/                          # stub agent (server_1.py), Step 7 inventory agent, A2A client (client_1.py)
├── scripts/
│   ├── verify.sh                      # end-to-end check of /a2a, /mcp, /v1 (+ CHECK_RATE_LIMIT=1, CHECK_OTEL=1)
│   ├── traffic.sh                     # demo traffic for the Konnect and CloudWatch dashboards
│   └── validate-config.sh             # schema check of config/kongctl and policy configs (no Konnect needed)
├── docs/
│   ├── demo.md                        # test and demo the finished setup (8-minute script)
│   ├── why-kong-on-aws.md             # the AWS-first case for (and against) adding Kong
│   ├── solution-overview.md           # solution summary, features, use cases, architecture steps
│   ├── concepts/                      # all flows, AgentCore + Kong, the LLM Gateway flow
│   ├── glossary.md                    # every acronym and product term used here
│   ├── troubleshooting.md             # per-step problems and fixes
│   ├── known-issues.md                # what to verify on the first live run, and open issues
│   └── teardown.md                    # remove everything, in a safe order
└── images/                            # SVG diagrams (+ generate_diagrams.py)
```

## Next steps and further reading

- **Add a second model provider** as another target of `nova-micro`, with failover or semantic routing. See [AI Model](https://developer.konghq.com/ai-gateway/entities/ai-model/).
- **Budgets in dollars** per team, with Konnect [AI cost management](https://developer.konghq.com/ai-gateway/model-cost-management/).
- **Proxy AgentCore-hosted MCP servers**, signed with SigV4. See [AI MCP Server](https://developer.konghq.com/ai-gateway/entities/ai-mcp-server/).
- **Alarms on AI traffic**: CloudWatch alarms on Step 9's token and guardrail metrics.
- **Kong docs:** [AI Gateway 2.x concepts](https://developer.konghq.com/ai-gateway/ai-gateway-v2-concepts/), [kongctl for AI Gateway](https://developer.konghq.com/ai-gateway/kongctl/), [migrating from Gateway 3.x AI plugins](https://developer.konghq.com/ai-gateway/v2-migration-guide/).
- **AWS docs:** [Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/), [ECS task IAM roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html), [Bedrock Guardrails](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails.html).
- **Protocols:** the [A2A protocol](https://a2a-protocol.org/) and the [Model Context Protocol](https://modelcontextprotocol.io/).
