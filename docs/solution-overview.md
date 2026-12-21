> **About this page.** The solution summary, features, use cases and architecture steps. For the step-by-step deployment, see the [README](../README.md).

# Guidance for Kong AI Gateway on AWS: LLM, MCP and Agent (A2A) Gateways

## Summary

Agents make three kinds of calls: to **models**, to **tools** over the Model Context Protocol (MCP) and to **other agents** over Agent-to-Agent (A2A). This guidance deploys **Kong AI Gateway 2.4** in your AWS account as one governed front door for all three. Every caller gets one identity, policies and analytics are shared across the three kinds of traffic, and the only path to Amazon Bedrock and Amazon Bedrock AgentCore is an IAM role you control.

It's for solution architects, platform teams, security teams and AI engineers who want to run multi-team, multi-agent GenAI on AWS without spreading credentials and policy across every application.

## Overview

The Kong AI Gateway data plane runs as an **Amazon ECS service on AWS Fargate**, in private subnets across two Availability Zones, behind a Network Load Balancer with an AWS Certificate Manager certificate. There are no servers or Kubernetes clusters to manage. **Kong Konnect** hosts the control plane: the AI Gateway configuration, the **Kong Identity** OAuth2 server and the analytics.

![Reference architecture: apps and agents call an NLB with a Kong Identity token; Kong AI Gateway on ECS Fargate signs calls to Bedrock, Bedrock Guardrails and AgentCore with its task role, and turns a REST API into MCP tools; Konnect manages configuration](../images/architecture/01-reference-architecture.svg)

Kong AI Gateway 2.x is a dedicated runtime (`kong/kong-ai-gateway`) with its own configuration model. Instead of generic services, routes and plugins, you declare what you mean:

- **AI Models and Model Providers**: the LLM Gateway.
- **AI MCP Servers**: the MCP Gateway.
- **AI Agents**: the Agent Gateway.
- **Auth Strategies, Consumers and AI Policies**: the identity and governance shared by all three.

Everything is declared in **kongctl** YAML files and applied to Konnect.

## Features and benefits

- **No AWS credentials outside IAM.** Kong signs calls to Bedrock, Bedrock Guardrails and AgentCore with AWS SigV4, using the Fargate task role. Apps and agents present an OAuth2 token, never an AWS key.
- **AgentCore stays IAM-only.** AgentCore Runtime keeps its default IAM inbound auth. Agents inside or outside AWS reach it through Kong with a token, and Kong is the only principal allowed to invoke it.
- **One OpenAI-compatible endpoint for Bedrock.** Any OpenAI SDK, LangChain or Strands client calls Bedrock models through Kong. To switch models or add providers, you change the gateway configuration, not the apps.
- **Bedrock Guardrails at the gateway.** Your existing guardrail runs on every prompt and response, for every app, with no code changes. It can cover non-Bedrock models published on the same gateway too.
- **Limits in tokens, not just requests.** Token-based rate limits per model, consumer or group, with dollar budgets available through Konnect cost management.
- **REST APIs become MCP tools.** Kong turns existing REST endpoints into MCP tools with no MCP server to write. It can also proxy and combine existing MCP servers.
- **Identity first.** Kong Identity issues short-lived client-credentials tokens. Every model, tool and agent endpoint requires one from the moment it's published.
- **One view of AI traffic.** Konnect records tokens, cost and latency per consumer across LLM, MCP and A2A calls. Optionally, the same traffic goes to AWS X-Ray and CloudWatch as OpenTelemetry GenAI traces and metrics, with a ready-made dashboard.
- **Everything as code.** Two CloudFormation templates for AWS, seven kongctl files for Kong, and validation of both without touching your accounts.

## Use cases

1. **Govern agent-to-agent traffic.** Publish agents on AgentCore and elsewhere behind one A2A front door, with consistent identity, limits and logs.
2. **Give agents tools without credential sprawl.** Expose REST APIs and MCP servers as governed MCP tools, with per-caller and per-tool access control.
3. **Use Bedrock and other providers through one API.** Standardize on the OpenAI format, route across providers, fail over, and keep apps provider-independent.
4. **Control AI cost.** Enforce token limits and budgets per team or agent inline, and see spend per consumer as it happens.
5. **Apply safety once.** Run Bedrock Guardrails and prompt guards at the gateway for every model and app.

## Architecture steps

1. **DNS and TLS.** Clients call `https://kong-dp.<domain>`. **Amazon Route 53** resolves it to an internet-facing **Network Load Balancer**, which terminates TLS 1.3 with an **ACM** certificate.
2. **Gateway.** The NLB forwards to **Kong AI Gateway 2.4** tasks on **Amazon ECS with AWS Fargate**, in private subnets in two Availability Zones. **AWS Secrets Manager** supplies each task's data plane certificate at start-up.
3. **Control plane.** Each task connects out, over mTLS through a **NAT gateway**, to its **Kong Konnect** AI Gateway. Configuration comes down and telemetry goes up. Prompts and responses never leave your VPC for Konnect.
4. **Identity.** Kong validates a **Kong Identity** token on every request and maps it to an AI Consumer. Requests without a valid token are rejected at the gateway.
5. **LLM Gateway.** Model calls run the **Amazon Bedrock Guardrails** and token-limit policies. Kong then calls the **Amazon Bedrock** Converse API, signed with the task role.
6. **Agent Gateway.** A2A calls are signed with the task role and forwarded to **Amazon Bedrock AgentCore Runtime**, which accepts only IAM-signed calls.
7. **MCP Gateway.** MCP tool calls become REST calls to your APIs. In the guide that's an inventory API sidecar in the same task.
8. **An agent that uses all three.** A Strands agent on AgentCore answers questions by calling the model and the MCP tools through Kong, with its Kong Identity secret in **AWS Secrets Manager**. A request limit on `/a2a` keeps a runaway caller from fanning out into unlimited model calls.
9. **Observability.** Kong and AgentCore write logs to **Amazon CloudWatch**. Konnect records per-consumer analytics. Optionally, an **AWS Distro for OpenTelemetry** collector in each task sends Kong's GenAI traces to **AWS X-Ray** and its metrics to **CloudWatch**.

## Deploy the guidance

You need an AWS account and a Kong Konnect account. To get one, subscribe to [Kong Konnect on the AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-77nhc3l2cn5im).

Follow the [README](../README.md):

1. [Build the AWS foundation](../1-aws-foundation.md): VPC, ECS cluster, ACM certificate.
2. [Run Kong AI Gateway on Fargate](../2-ai-gateway-on-fargate.md), managed from Konnect.
3. [Set up Kong Identity](../3-kong-identity.md) as the token issuer for every endpoint.
4. [Put an AgentCore agent behind the Agent Gateway](../4-a2a-agentcore.md), with SigV4.
5. [Turn a REST API into MCP tools](../5-mcp-gateway.md).
6. [Put Amazon Bedrock behind the LLM Gateway](../6-llm-gateway-bedrock.md), with Guardrails and token limits.
7. [Connect the agent to the model and tools](../7-agent-model-tools.md).
8. [Rate limit the agent](../8-rate-limit.md).
9. Optional: [see Kong's AI traffic in AWS X-Ray and CloudWatch](../9-observability.md).

Then run [`scripts/verify.sh`](../scripts/verify.sh), and see [docs/demo.md](demo.md) for a 8-minute walkthrough.
