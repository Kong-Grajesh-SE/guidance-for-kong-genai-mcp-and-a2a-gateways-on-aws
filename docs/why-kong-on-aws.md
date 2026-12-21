# Why Kong, if I already have AWS?

This page is for readers who already run GenAI on AWS and would rather not add a third-party product without a good reason. That's a reasonable default. The goal here is to show where Kong actually helps, where it doesn't, and how it fits with the AWS services you already use, so you can decide for yourself.

Back to the [README](../README.md).

## What AWS gives you for GenAI

AWS covers a lot of the GenAI stack natively, and covers it well.

| AWS service | What it does well for GenAI |
|---|---|
| **Amazon Bedrock** | Managed access to many foundation models (from Amazon, Anthropic, Meta, Mistral and others) through one AWS API, with IAM, VPC endpoints and CloudTrail built in. **Application inference profiles** with cost allocation tags let you attribute model spend to teams or apps in Cost Explorer. |
| **Bedrock Guardrails** | Content filters, denied topics, word filters, PII detection and contextual grounding checks. The standalone **ApplyGuardrail** API can check text for models that aren't on Bedrock too, as long as your code calls it. |
| **Bedrock AgentCore** | A managed runtime for agents and MCP servers (Runtime), plus **AgentCore Gateway**, which turns APIs and Lambda functions into MCP tools and offers semantic tool search, and **AgentCore Identity** for inbound and outbound credentials. Step 4 of this guide deploys an A2A agent to AgentCore Runtime. |
| **IAM** (and ECS task roles) | Fine-grained, auditable permissions for every AWS call, with no long-lived keys when you use roles. |
| **Amazon ECS with AWS Fargate** | Runs containers without servers or clusters to manage. This guide runs Kong's data plane on it. |
| **Amazon API Gateway** | Managed API front door with request throttling, usage plans and API keys, authorizers and WAF integration. |
| **ALB / NLB** | Load balancing and TLS termination. This guide uses an NLB. |
| **AWS WAF** | Protection against common web exploits and bots at the edge. |
| **Amazon CloudWatch** | Logs, metrics, alarms and dashboards. Kong's task logs and AgentCore's runtime logs both land here. |
| **AWS Secrets Manager** | Stores and rotates credentials. This guide keeps Kong's data plane certificate there. |
| **Amazon MemoryDB / ElastiCache** | Managed Redis-compatible data stores, usable as fast caches and vector stores. |

If all your traffic is one team calling Bedrock models from code you control, this list is very likely enough.

## Where the gaps show up in practice

The gaps aren't in any single AWS service. They show up once the *number* of things grows: more teams, more agents, more tools, more than one model provider, more than one environment. These are the patterns where a gateway layer like Kong earns its place.

**1. One policy layer across model providers, including ones outside Bedrock.**
Bedrock already gives you one API across the models it hosts. If teams also call providers that aren't on Bedrock (OpenAI directly, a self-hosted model, another cloud's model service), each integration brings its own SDK, keys and logging. Kong's **AI Models** put Bedrock and those other providers behind the same OpenAI-compatible endpoint. Authentication, limits and logging then work the same way wherever the model lives (Step 6).

**2. The same governance for LLM, MCP and agent-to-agent traffic.**
AWS has strong pieces for each kind of traffic (Bedrock for models, AgentCore Gateway for MCP tools, AgentCore Runtime for agents), each with its own configuration. Kong handles all three on one data plane, as AI Models, AI MCP Servers and AI Agents. One consumer identity and one policy can then apply across a model call, the tool call it triggers and the agent it delegates to. The [all-flows concept doc](concepts/all-flows.md) shows this.

**3. Budgets counted in tokens or dollars, enforced per consumer or group.**
API Gateway throttles by *requests* per second. Bedrock's cost allocation tags tell you *afterwards* who spent what, and AWS Budgets can alert you. Kong's **AI Rate Limiting Advanced** policy enforces limits *inline*, counted in tokens or cost, per consumer, consumer group, model or provider (Step 6). Konnect cost management adds dollar budgets. Counters can be shared across gateway tasks through Redis, which on AWS can be ElastiCache or MemoryDB.

**4. Guardrails applied once, at the gateway.**
Bedrock Guardrails can protect non-Bedrock models through the ApplyGuardrail API, but each application has to call it. Kong's **AI AWS Guardrails** policy calls your existing Bedrock guardrail from the gateway on requests and responses, so every model that uses it is covered without app changes (Step 6). Your guardrail definitions stay in Bedrock.

**5. Semantic caching and prompt-level controls.**
Kong's semantic cache returns a cached response when a new prompt *means* the same thing as an earlier one, using Redis as the vector store. That's different from Bedrock's model-level prompt caching, which reuses a repeated prompt prefix inside one model call. Kong also has prompt guard and sanitizer policies that run without a call to AWS.

**6. One identity layer for the humans, apps and agents calling you.**
IAM governs what *Kong* may do in AWS. Separately, you need to know *who is calling Kong*. Kong applies key auth or OpenID Connect at the gateway, with Kong Identity (Step 3), Amazon Cognito or another provider as the issuer. It maps callers to consumers and consumer groups, which limits and analytics then use.

**7. Callers outside AWS, without AWS credentials.**
Agents in another cloud, on-premises or at a partner can call agents on AgentCore and models on Bedrock with an OAuth2 token. Kong signs the AWS side with its own IAM role (Step 4), so nothing outside your account holds AWS credentials.

**8. The same policy across accounts, regions and environments.**
Konnect manages any number of data planes from one AI Gateway definition. The same models, agents, MCP servers and policies can run on Fargate in several accounts or regions, and on data planes outside AWS if part of your estate lives elsewhere.

**9. AI-aware observability in one place.**
Kong records token counts, cost, model, latency and consumer for each AI request in Konnect, along with A2A and MCP traffic. Its OpenTelemetry policy exports GenAI traces and metrics to an ADOT collector, and from there to X-Ray and CloudWatch, next to the rest of your AWS telemetry (Step 9).

> **Note on scope.** This guide configures points 1 (with one provider), 2, 3 (token limits), 4, 6, 7 and 9 (Step 9 is optional). Semantic caching, dollar budgets, a second provider and multi-region data planes are described in each step's **Go further** section but not deployed.

## How Kong uses the AWS services you already pay for

Kong adds to your AWS footprint. It doesn't route around it. Here is what this repo actually wires up:

| AWS service | How this guide uses it | Where |
|---|---|---|
| **Amazon ECS on AWS Fargate** | Runs the Kong AI Gateway data plane as two tasks across two Availability Zones. | Step 2 |
| **IAM (ECS task role)** | The only way Kong gets AWS permissions. Its policy allows invoking Bedrock models, applying guardrails and invoking AgentCore runtimes in this account, and nothing else. | Steps 2, 4, 6 |
| **Network Load Balancer** | Kong's public entry point, TLS 1.3, health-checking Kong's readiness endpoint. | Step 2 |
| **AWS Certificate Manager** | Wildcard certificate on the NLB, validated through Route 53 by CloudFormation, renewed by AWS. | Step 1 |
| **Route 53** | Domain, certificate validation and the `kong-dp.<domain>` alias. | Steps 1, 2 |
| **Secrets Manager** | Holds the data plane's mTLS certificate and key, injected into the task at start-up, and the Step 7 agent's Kong Identity client secret. | Steps 2, 7 |
| **Amazon VPC + NAT gateway** | Private subnets for the tasks; outbound access to Konnect and AWS APIs. | Step 1 |
| **Bedrock AgentCore** | Hosts the A2A agent with its default IAM auth; Kong invokes it with SigV4. In Step 7 the agent calls the model and tools through Kong. | Steps 4, 7 |
| **Amazon Bedrock** | Serves the model behind `/v1` through the Converse API. | Step 6 |
| **Bedrock Guardrails** | The guardrail Kong applies to prompts and responses. | Step 6 |
| **CloudWatch** | Kong task logs, AgentCore runtime logs, ECS Container Insights; with Step 9, Kong's GenAI metrics and a dashboard. | Steps 2, 4, 7 |
| **AWS X-Ray** | Optional: one trace per request through Kong, with GenAI attributes, through the ADOT collector. | Step 9 |
| **ElastiCache / MemoryDB** | Not deployed. The optional backend for shared rate-limit counters and semantic caching. | Go further |

## Who owns what

| AWS-managed | Kong-managed | Your responsibility |
|---|---|---|
| Fargate compute and patching | Konnect control plane (SaaS) | The Kong image version you pin |
| ECS service scheduling | Kong Identity (OAuth2 server) | Scope of the task role policy |
| Network Load Balancer | Konnect analytics | kongctl files and CloudFormation templates |
| ACM certificate issuance and renewal | Kong AI Gateway releases | Konnect PAT, client secrets, data plane certificate |
| Route 53 DNS service | | Agent code (`server_1.py`, …) |
| Bedrock models and Guardrails service | | Guardrail definitions in Bedrock |
| AgentCore runtime | | Domain and DNS records |
| IAM, Secrets Manager, CloudWatch | | Cost monitoring and clean-up |

The Kong data plane runs in **your** account, so choosing and upgrading the Kong image is your job. Fargate takes care of the hosts. The control plane (Konnect) and the Kong Identity service are run by Kong. AWS runs everything Kong calls.

## When you probably don't need Kong

Being honest about this makes the rest of the page more useful:

- **One provider, and it's Bedrock.** Bedrock's single API, IAM, Guardrails and inference profiles cover you well.
- **One team, one or two apps.** Per-app integration is cheap when there are few apps. A shared gateway adds another component to run.
- **Low volume or early prototyping.** Budgets and caching matter less when spend is small and usage is predictable.
- **Your agents and tools all live in AgentCore, and so do their callers.** AgentCore Gateway and AgentCore Identity may be all the tool governance you need.
- **You need only request-count throttling and API keys.** Amazon API Gateway usage plans do this natively.

In any of these cases, you can start AWS-only and add a gateway later. Kong can sit in front of the same Bedrock and AgentCore endpoints without changing them.

## A decision checklist

Answer yes or no. If you answer **yes to two or more**, Kong is likely worth evaluating. If you answer **yes to none or one**, AWS-native services alone are probably the simpler choice for now.

- [ ] Do teams call **model providers outside Bedrock**, or plan to?
- [ ] Do you need **per-team or per-agent budgets in tokens or dollars**, enforced inline rather than reported afterwards?
- [ ] Do you want the **same auth, limits and logging** across LLM calls, MCP tool calls and agent-to-agent calls?
- [ ] Do agents **outside AWS** (another cloud, on-prem, a partner) need to call agents or tools that run on AgentCore?
- [ ] Do you need the **same AI policy across several AWS accounts or regions**, or outside AWS?
- [ ] Do you want Bedrock Guardrails applied **without changing application code**?
- [ ] Is **duplicate prompt traffic** a meaningful share of your spend (where semantic caching could help)?

## Getting Kong on AWS

Kong Konnect is available on the [AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-77nhc3l2cn5im), so you can buy it through your AWS account. Kong also has an [AWS Marketplace partner page](https://konghq.com/partners/awsmarketplace). Check the listing for current terms, since Marketplace offers change over time.

## Sources

Checked against the vendors' own documentation in December 2026:

- Kong: [AI Gateway 2.x concepts](https://developer.konghq.com/ai-gateway/ai-gateway-v2-concepts/), [AI Agent](https://developer.konghq.com/ai-gateway/entities/ai-agent/), [AI MCP Server](https://developer.konghq.com/ai-gateway/entities/ai-mcp-server/), [Bedrock provider](https://developer.konghq.com/ai-gateway/ai-providers/bedrock/), [AI AWS Guardrails policy](https://developer.konghq.com/ai-gateway/policies/ai-aws-guardrails/), [AI Rate Limiting Advanced policy](https://developer.konghq.com/ai-gateway/policies/ai-rate-limiting-advanced/), [OpenID Connect auth strategy](https://developer.konghq.com/ai-gateway/openid-connect/), [kongctl for AI Gateway](https://developer.konghq.com/ai-gateway/kongctl/).
- AWS: [ApplyGuardrail API](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-use-independent-api.html), [Bedrock application inference profiles](https://docs.aws.amazon.com/bedrock/latest/userguide/cost-mgmt-application-inference-profiles.html), [AgentCore Runtime inbound auth](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html), [AgentCore Gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway.html), [ECS task IAM roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html), [API Gateway request throttling](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-request-throttling.html).
