> **Concept doc. No commands.** How Amazon Bedrock AgentCore (where agents run) and Kong AI Gateway (how agents connect) split the work. Back to the [README](../../README.md#architecture).

# Kong AI Gateway and Amazon Bedrock AgentCore

![A2A flow: a calling agent gets a Kong Identity token, calls Kong, and Kong signs the call to AgentCore Runtime with SigV4 using its ECS task role](../../images/step4-a2a/01-a2a-flow.svg)
*Step 4's A2A path: an OAuth2 token in, a SigV4 signature out.*

## Two jobs, two products

**AgentCore runs agents.** AgentCore Runtime hosts agent code and scales it. It keeps sessions isolated and checks every inbound call, by default with IAM (SigV4). AgentCore Gateway turns APIs into MCP tools for agents, and AgentCore Identity holds the credentials agents use outbound.

**Kong AI Gateway connects them.** It puts one front door, with one identity and one set of policies, in front of everything an agent calls or is called by:

- models, on Bedrock and elsewhere
- MCP tools, from REST APIs or existing MCP servers
- other agents, on AgentCore and elsewhere

Neither replaces the other. AgentCore makes agents easy to run. Kong keeps the traffic between agents, models and tools governed as their number grows.

## How they meet in this guide

| Concern | AgentCore | Kong AI Gateway |
|---|---|---|
| Where the agent's code runs | ✅ Runtime | |
| Who may call the agent | IAM: only the Kong task role (SigV4) | Kong Identity tokens, checked per request, mapped to consumers |
| Agents and clients outside AWS | Would need AWS credentials | Need only an OAuth2 token |
| Agent Card discovery | Serves the card | Rewrites the card's URLs to the gateway, so callers never learn the runtime URL |
| Limits and analytics across agents, models and tools | Per service | One consumer identity across A2A, MCP and LLM traffic |
| Logs and traces | Runtime logs in CloudWatch | Per-request analytics in Konnect; GenAI traces and metrics in X-Ray and CloudWatch (Step 9) |

## Why SigV4, and not a shared token

AgentCore Runtime accepts **either** IAM (SigV4) **or** JWT bearer tokens for inbound auth, not both ([AWS docs](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html)). Kong AI Gateway 2.x can sign upstream calls with SigV4 (`upstream.auth.type: aws` on the AI Agent), so the runtime keeps IAM:

- **Only one principal can invoke the agent:** Kong's task role. You see and revoke that in IAM like any other access.
- **Callers' tokens stop at the gateway.** AgentCore never has to trust a third-party issuer, and a leaked caller token can't be replayed straight to AWS.
- **One runtime.** The 3.x version of this guide needed a second, JWT-authorized runtime because Kong couldn't sign. That's gone.

## Agents inside AgentCore calling out

The same gateway works in the other direction. An agent running on AgentCore can use Kong for its own outbound calls, which is exactly what the [Step 7](../../7-agent-model-tools.md) agent does:

- `https://kong-dp.<domain>/v1` for models (Step 6)
- `/mcp` for tools (Step 5)
- `/a2a` routes for other agents (Step 4)

It needs a Kong Identity token. The Step 7 agent reads its client secret from Secrets Manager with its own IAM role; AgentCore Identity can also hold it as an OAuth2 credential provider. Either way, the agent needs no model API keys and no per-tool credentials.
