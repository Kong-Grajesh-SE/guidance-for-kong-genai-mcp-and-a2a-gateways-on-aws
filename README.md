# Kong AI Gateway on AWS: LLM, MCP and Agent (A2A) Gateways with Amazon ECS, Bedrock and AgentCore

You're probably already building GenAI on AWS with Bedrock models, AgentCore-hosted agents and IAM. As more teams and agents come online, every model call, tool call and agent-to-agent call needs the same things: to know who's calling, limits, logging and one place to change policy.

This guide deploys **Kong AI Gateway 2.4** inside your AWS account as that shared front door. It runs on **Amazon ECS with AWS Fargate**, behind a Network Load Balancer with an ACM certificate. Kong calls Bedrock and AgentCore with an **IAM task role**, so no app or agent ever holds AWS credentials. **Kong Konnect** manages the configuration, declared in **kongctl** files. Kong adds a consistent identity, policy and visibility layer on top of the AWS services you already use, and replaces none of them.

> **Coming from the earlier version of this guide?** It used Kong Gateway 3.14's AI plugins on Amazon EKS. This version uses the dedicated Kong AI Gateway 2.x runtime (`kong/kong-ai-gateway`), and changes four things:
> - It runs on Fargate instead of EKS, so there's no cluster to run.
> - Its configuration is kongctl files instead of decK.
> - Kong signs calls to AgentCore with SigV4, so the agent keeps IAM-only auth.
> - It adds an LLM Gateway step with Bedrock Guardrails.
>
> The 3.14 version is in this repo's history, at commit `e5c8542`.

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
| **CloudWatch / X-Ray** | AI-specific analytics (tokens, cost, model, latency per consumer) for LLM, MCP and A2A traffic in Konnect. Also as OpenTelemetry GenAI traces in X-Ray and metrics in CloudWatch, next to the rest of your AWS telemetry (Step 7). |

The full, even-handed comparison, including when you **don't** need Kong, is in [docs/why-kong-on-aws.md](docs/why-kong-on-aws.md).

![Side-by-side diagram: an AWS-only GenAI stack where each app integrates separately with Bedrock, AgentCore and tools, versus the same AWS services with a Kong AI Gateway data plane on ECS Fargate in front](images/architecture/10-aws-only-vs-aws-plus-kong.svg)
*Left: each app wires itself to each AWS service. Right: the same AWS services, with Kong in front applying shared policy.*

## Architecture

![Reference architecture: apps and agents call an NLB with a Kong Identity token; Route 53 and ACM provide the name and TLS; Kong AI Gateway 2.4 runs as two ECS Fargate tasks in private subnets across two AZs with an echo-api sidecar; the task role signs calls to Amazon Bedrock, Bedrock Guardrails and Bedrock AgentCore Runtime; Secrets Manager supplies the data plane certificate; Konnect hosts the AI Gateway control plane, Kong Identity and analytics](images/architecture/01-reference-architecture.svg)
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
3. **Kong checks the caller.** The `kong-identity` auth strategy validates the token and maps it to an AI Consumer. A missing or bad token gets `401` here, and nothing reaches AWS.
4. **Kong runs the entity's policies and signs the upstream call.** For `/a2a` that's the AI Agent, which signs the call to AgentCore with **SigV4 using the ECS task role**. For `/llm/v1` it's the AI Model, which runs the Bedrock Guardrail and the token limit, then signs the call to Bedrock the same way.
5. **The AWS service does the work.** AgentCore runs the agent, which accepts only IAM-signed calls. Bedrock runs the model.
6. **The response comes back the same way**, through Kong and the NLB.
7. **Everyone gets the logs they need.** Kong sends analytics to Konnect, and AgentCore and Kong write logs to CloudWatch.

Deeper dives:
- [All three flows, one gateway](docs/concepts/all-flows.md): LLM, MCP and A2A on one data plane, with one identity.
- [Kong AI Gateway and Amazon Bedrock AgentCore](docs/concepts/kong-ai-gateway-and-agentcore.md): who does what, and why SigV4.
- [The LLM Gateway flow](docs/concepts/llm-gateway-flow.md): one model call, step by step.
- [Solution overview](docs/solution-overview.md): summary, features, use cases and architecture steps.

## What you'll build

When you finish Steps 1 to 6 (and the optional Step 7) you'll have:

- A **VPC** with public and private subnets in two Availability Zones, an **ECS cluster** and a wildcard **ACM certificate**, from one CloudFormation stack.
- **Kong AI Gateway 2.4.1** running as two **Fargate tasks**, connected to a **Konnect AI Gateway** named `kong-aws`, with:
  - an **IAM task role** as its only AWS identity
  - its data plane certificate in **Secrets Manager**
  - a public HTTPS endpoint, `kong-dp.<your domain>`
- **Kong Identity** issuing short-lived client-credentials tokens, and an auth strategy that makes every endpoint require one (Step 3).
- An **A2A agent on Bedrock AgentCore**, with IAM-only inbound auth, reachable through Kong at `/a2a` with a token (Step 4).
- An **MCP server** at `/mcp` that turns a REST API into two MCP tools (Step 5).
- An **OpenAI-compatible LLM endpoint** at `/llm/v1`, backed by a Bedrock model, with a **Bedrock Guardrail** and a **token rate limit** (Step 6).
- Optionally, Kong's **GenAI traces in AWS X-Ray** and **token, latency, A2A and MCP metrics in CloudWatch**, with a ready-made dashboard, through an ADOT collector sidecar (Step 7).

All Kong configuration lives in seven kongctl files under [`config/kongctl/`](config/kongctl/). Each step adds to it without removing anything.

**Cost while it runs.** The main ongoing costs are the NAT gateway, the NLB, two small Fargate tasks (1 vCPU, 2 GB) and the AgentCore runtime when it's invoked, plus Bedrock tokens for what you send. Run [Clean up](#clean-up) when you're done.

## Who this is for

You don't need container or Kubernetes expertise. Every command is copy-paste, and the step docs explain what each one does. You do need to be comfortable running AWS CLI commands in a terminal.

| You are… | Read this first | Then |
|---|---|---|
| **Cloud architect** | [Why Kong on AWS](docs/why-kong-on-aws.md), [Architecture](#architecture) | [docs/concepts/](docs/concepts/) |
| **Security lead** | [Step 2's task role](2-ai-gateway-on-fargate.md#what-it-does-in-plain-english), [Step 3](3-kong-identity.md) and [Step 4's auth table](4-a2a-agentcore.md#how-the-two-sides-authenticate) | [Known issues: security](docs/known-issues.md#security-and-privacy) |
| **FinOps / IT lead** | [What you'll build](#what-youll-build) (cost), [Step 6's token limit](6-llm-gateway-bedrock.md#see-the-token-limit) | [Clean up](#clean-up) |
| **Platform engineer** | [Prerequisites](#prerequisites), then Steps 1 to 7 in order | [docs/troubleshooting.md](docs/troubleshooting.md) |
| **Presenting at an event** | [docs/demo.md](docs/demo.md) | [Known issues: verify on the first live run](docs/known-issues.md#verify-on-the-first-live-run) |

Terms like MCP, A2A, data plane, task role and SigV4 are defined in the [glossary](docs/glossary.md).

## Prerequisites

### Accounts

- **AWS account** with permission to create VPCs, ECS clusters, IAM roles, CloudFormation stacks, Route 53 records, ACM certificates, Secrets Manager secrets, Bedrock guardrails and Bedrock AgentCore runtimes in `us-west-2`. Route 53 Domains uses `us-east-1`. The AgentCore CLI deploys with CDK and bootstraps it on first use.
- **Kong Konnect account.** Subscribe to [Kong Konnect on the AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-77nhc3l2cn5im). You'll create a **Personal Access Token** in Step 2. The guide uses the Konnect **US** region.
- **Amazon Bedrock** model access in `us-west-2`. The guide uses Amazon Nova Lite, which needs no extra sign-up.

### Tools

| Tool | What it's for in this guide | Used in |
|---|---|---|
| [AWS CLI v2](https://docs.aws.amazon.com/cli/latest/userguide/cli-chap-getting-started.html) | CloudFormation, Route 53, Secrets Manager, Bedrock, AgentCore | All steps |
| [kongctl](https://developer.konghq.com/kongctl/) **1.33+** | Declares the AI Gateway, Kong Identity, agent, MCP server, model and policies in Konnect | Steps 2–6 |
| [curl](https://curl.se/) 7.82+ | Calls the gateway (`--json`) | All |
| [jq](https://jqlang.org/) | Extracts values from JSON output | All |
| [openssl](https://www.openssl.org/) | Generates the data plane certificate | Step 2 |
| [jwt-cli](https://github.com/mike-engel/jwt-cli) | Decodes access tokens (optional) | Steps 3, demo |
| Python + [uv](https://docs.astral.sh/uv/) | Runs the sample agents ([setup](code/a2a/python-a2a-sdk-install.md)) | Steps 4, 6 |
| npm + [AgentCore CLI](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-get-started-cli.html) | Creates and deploys the AgentCore agent (tested with 1.1.0) | Step 4 |
| [awscurl](https://pypi.org/project/awscurl/) | Sends SigV4-signed requests straight to AgentCore | Step 4 |

No `kubectl`, `eksctl`, `helm` or decK needed.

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

- Creates the `kong-aws` AI Gateway in Konnect with kongctl, and registers a data plane certificate whose key goes to Secrets Manager.
- Deploys a second stack with two Kong tasks across two AZs, the task role, an NLB (TLS 1.3) and the `kong-dp.<your domain>` record.

**Verify.** Konnect lists two connected nodes, and `curl https://kong-dp.<your domain>` returns Kong's `404` "no Route matched".

### Step 3: One token issuer for every agent, with Kong Identity

**Full doc:** [3-kong-identity.md](3-kong-identity.md)

**Why.** Agents calling models, tools and other agents need short-lived tokens that the gateway checks, so every caller is known and limited. This guide sets up identity *before* publishing anything, so no endpoint is ever open.

**What it does.** Declares a Kong Identity authorization server, scope, claim and client in kongctl, and gets a token the way an agent would. Then it adds an `openid-connect` **auth strategy** that validates those tokens, and maps the client to an AI Consumer.

**Verify.** A decoded token shows your issuer, the `kong-aws-ai-gateway` audience and your client ID, and Konnect lists the `kong-identity` strategy.

### Step 4: Put an AgentCore agent behind Kong's Agent (A2A) Gateway

**Full doc:** [4-a2a-agentcore.md](4-a2a-agentcore.md)

**Why.** AgentCore runs agents. Kong gives every other agent, inside AWS or not, one A2A endpoint with consistent identity, policy and analytics, without handing out AWS credentials.

**What it does.** Runs a hello-world A2A agent locally, then deploys it to AgentCore with **default IAM inbound auth**. It then publishes the agent through Kong at `/a2a` as an **AI Agent** that requires a Kong Identity token and **signs the call with SigV4** using the task role.

**Verify.** Without a token: `401` from Kong. With a token: the agent's `that's the response` artifact. A direct unsigned call to AgentCore: `Missing Authentication Token`.

### Step 5: Turn a REST API into MCP tools with Kong's MCP Gateway

**Full doc:** [5-mcp-gateway.md](5-mcp-gateway.md)

**Why.** Agents call tools over MCP. Routing those calls through Kong gives tool access the same identity, limits and analytics as model and agent traffic, with no MCP server to write.

**What it does.** Publishes an **AI MCP Server** (`conversion-listener`) at `/mcp` that turns two REST endpoints of the `echo-api` sidecar into the tools `check-inventory` and `list-orders`. Sessions are encrypted into the session ID, so any task can serve any call.

**Verify.** `tools/list` returns both tools, `tools/call` returns the echoed REST request, and calls without a token get `401`.

### Step 6: Put Amazon Bedrock behind Kong's LLM Gateway, with Guardrails and token limits

**Full doc:** [6-llm-gateway-bedrock.md](6-llm-gateway-bedrock.md)

**Why.** Model calls are most of the traffic. One OpenAI-compatible endpoint, signed with the task role, means no app needs Bedrock permissions. A guardrail and token limits applied at the gateway cover every app.

**What it does.**

- Creates a Bedrock Guardrail (denied topic, prompt-attack filter, email masking).
- Publishes a Bedrock model as the **AI Model** `bedrock-chat` at `/llm/v1`, with the `ai-aws-guardrails` and `ai-rate-limiting-advanced` policies.
- Calls it with `curl` and the OpenAI Python SDK.

**Verify.** A chat completion returns a Bedrock answer, an investment-advice prompt is blocked at the gateway, and repeated calls hit `429`.

### Step 7 (optional): See Kong's AI traffic in AWS X-Ray and CloudWatch

**Full doc:** [7-observability.md](7-observability.md)

**Why.** Your operations team works in CloudWatch. This step puts Kong's AI telemetry next to the AgentCore, ECS and NLB data they already watch.

**What it does.**

- Re-deploys Step 2's stack with `EnableObservability=true`. That adds an **ADOT collector** sidecar, Kong request tracing, a narrowly scoped X-Ray and CloudWatch permission, and a **CloudWatch dashboard**.
- Applies one global **OpenTelemetry AI Policy**, so every model, MCP and A2A call exports GenAI spans and metrics.

**Verify.** X-Ray lists traces for `/llm/v1`, `/mcp` and `/a2a`. CloudWatch lists `gen_ai.*` and `kong.gen_ai.*` metrics in the `KongAIGateway` namespace, and the dashboard shows them.

## Test and demo

After Step 6, [`scripts/verify.sh`](scripts/verify.sh) checks the whole setup in one command:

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

Add `CHECK_OTEL=1` after Step 7 to also check X-Ray and CloudWatch. [docs/demo.md](docs/demo.md) explains each check, and gives a **7-minute demo script** with a pre-event checklist and fallbacks. To check the kongctl files without Konnect access (for example after a kongctl upgrade), run [`scripts/validate-config.sh`](scripts/validate-config.sh).

## Clean up

[docs/teardown.md](docs/teardown.md) removes everything, in a safe order:

1. the Bedrock guardrail
2. the AgentCore runtime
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
├── 7-observability.md                 # Step 7 (optional): OpenTelemetry → ADOT → X-Ray + CloudWatch dashboard
├── infra/
│   ├── 01-foundation.yaml             # CloudFormation: VPC, NAT, ECS cluster, ACM certificate
│   └── 02-ai-gateway-fargate.yaml     # CloudFormation: task roles, NLB, Fargate service, Route 53 alias,
│                                      #   optional ADOT sidecar + CloudWatch dashboard (Step 7)
├── config/kongctl/                    # Kong configuration, applied in order
│   ├── 02-ai-gateway.yaml             # AI Gateway + data plane certificate
│   ├── 03a-kong-identity.yaml         # Kong Identity auth server, scope, claim, client
│   ├── 03b-auth-strategy.yaml         # openid-connect auth strategy + AI Consumer
│   ├── 04-a2a-agent.yaml              # AI Agent → AgentCore, SigV4
│   ├── 05-mcp-server.yaml             # AI MCP Server, REST → MCP tools
│   ├── 06-llm-bedrock.yaml            # Bedrock provider, AI Model, Guardrails + token-limit policies
│   └── 07-observability.yaml          # global OpenTelemetry policy → ADOT sidecar (Step 7)
├── code/a2a/                          # sample A2A agent (server_1.py) and client (client_1.py)
├── scripts/
│   ├── verify.sh                      # end-to-end check of /a2a, /mcp, /llm (+ X-Ray/CloudWatch with CHECK_OTEL=1)
│   └── validate-config.sh             # schema check of config/kongctl and policy configs (no Konnect needed)
├── docs/
│   ├── demo.md                        # test and demo the finished setup (7-minute script)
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

- **Add a second model provider** as another target of `bedrock-chat`, with failover or semantic routing. See [AI Model](https://developer.konghq.com/ai-gateway/entities/ai-model/).
- **Budgets in dollars** per team, with Konnect [AI cost management](https://developer.konghq.com/ai-gateway/model-cost-management/).
- **Proxy AgentCore-hosted MCP servers**, signed with SigV4. See [AI MCP Server](https://developer.konghq.com/ai-gateway/entities/ai-mcp-server/).
- **Alarms on AI traffic**: CloudWatch alarms on Step 7's token and guardrail metrics.
- **Kong docs:** [AI Gateway 2.x concepts](https://developer.konghq.com/ai-gateway/ai-gateway-v2-concepts/), [kongctl for AI Gateway](https://developer.konghq.com/ai-gateway/kongctl/), [migrating from Gateway 3.x AI plugins](https://developer.konghq.com/ai-gateway/v2-migration-guide/).
- **AWS docs:** [Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/), [ECS task IAM roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html), [Bedrock Guardrails](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails.html).
- **Protocols:** the [A2A protocol](https://a2a-protocol.org/) and the [Model Context Protocol](https://modelcontextprotocol.io/).
