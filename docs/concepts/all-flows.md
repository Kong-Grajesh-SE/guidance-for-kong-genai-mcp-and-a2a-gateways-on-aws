> **Concept doc. No commands.** How LLM, MCP and A2A traffic share one Kong AI Gateway data plane on Fargate. Back to the [README](../../README.md#architecture).

# All three flows, one gateway

![Reference architecture: apps and agents call an NLB with a Kong Identity token; Kong AI Gateway on ECS Fargate signs calls to Bedrock, Bedrock Guardrails and AgentCore with its task role, and turns a REST API into MCP tools; Konnect manages configuration](../../images/architecture/01-reference-architecture.svg)
*The reference architecture this guide deploys.*

An agent doing real work makes three kinds of calls: it asks a **model** what to do, calls **tools** to do it, and hands sub-tasks to **other agents**. Each kind needs the same things: to know who is calling, to limit them, to log what happened and to hold the right credentials for the upstream. Kong AI Gateway gives each kind its own entity, then applies the same identity, policies and analytics to all of them.

| Traffic | Kong entity | Endpoint in this guide | Upstream | Kong authenticates to the upstream with |
|---|---|---|---|---|
| **LLM** | AI Model `nova-micro` + Model Provider `aws-bedrock` | `/v1/chat/completions` (OpenAI format) | Amazon Bedrock Converse API | SigV4, ECS task role |
| **MCP** | AI MCP Server `inventory-tools` (`conversion-listener`) | `/mcp` (Streamable HTTP) | A REST API (the `inventory-api` sidecar) | Nothing needed: it's on `localhost` |
| **A2A** | AI Agent `agentcore-hello` (`a2a`) | `/a2a` (A2A JSON-RPC) | Bedrock AgentCore Runtime | SigV4, ECS task role |

## What they share

- **One identity.** The same `kong-identity-oidc` auth strategy (Step 3) is attached to all three, so one Kong Identity token works everywhere. The token's `client_id` maps to one AI Consumer, `demo-agent`. Calls without a valid token get a `401` from Kong before any upstream is touched.
- **One AWS identity.** Kong reaches AWS only through the Fargate task role. Callers never hold AWS credentials, and AWS sees exactly one principal that you can scope, audit and revoke in IAM.
- **One place for policy.** AI Policies such as `ai-aws-guardrails` or `ai-rate-limiting-advanced` attach to a model, a consumer or a consumer group, or apply globally. The same policy types work on any provider published on the gateway.
- **One analytics view.** Konnect records each request with its consumer: tokens and cost for model calls, tool names for MCP, task metadata for A2A. With the optional Step 9, the same requests also show up as OpenTelemetry traces in X-Ray and metrics in CloudWatch.
- **One declarative source.** All of it lives in the kongctl files under [`config/kongctl/`](../../config/kongctl/), applied in order.

## The chain Step 7 builds

In [Step 7](../../7-agent-model-tools.md), you ask the inventory agent on AgentCore "Is KONG-456 in stock? And how many orders are pending?":

1. Your question arrives at `/a2a`: an **A2A** call. Kong checks your token, and Step 8's request limit, then signs the call to the agent's AgentCore runtime.
2. The agent asks `nova-micro` what to do: an **LLM** call. Kong checks the agent's token, runs the guardrail and the token limit, then signs the call to Bedrock.
3. Nova asks for `check_inventory` and `list_orders`, and the agent calls them: **MCP** calls. Kong checks the same token and calls the inventory API.
4. The agent sends the tool results back to `nova-micro`, which writes the answer: another **LLM** call.

Every hop shows up in Konnect under the same Kong Identity client. None of them needed a credential other than a short-lived token, and the agent knows only Kong's URL.

## What this guide doesn't build yet

These parts of the picture appear in Kong's and AWS's docs, but have no steps here yet:

- A second model provider with failover, or semantic routing between models.
- Semantic caching (needs ElastiCache or MemoryDB as the vector store).
- Dollar budgets with Kong Identity Principals.
- Proxying MCP servers hosted on AgentCore Gateway (`upstream-server` with SigV4).

Each step's **Go further** section points at the relevant docs.
