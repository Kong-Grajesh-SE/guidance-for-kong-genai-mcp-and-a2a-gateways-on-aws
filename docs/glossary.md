# Glossary

These are plain-language definitions for every acronym and product term used in this guide, in alphabetical order. Back to the [README](../README.md).

| Term | What it means here |
|---|---|
| **A2A (Agent2Agent protocol)** | An open protocol that lets AI agents talk to each other: one agent sends a task, another works on it and returns results. Agents describe themselves with an **Agent Card**. Step 4 uses it. See [a2a-protocol.org](https://a2a-protocol.org/). |
| **ADOT (AWS Distro for OpenTelemetry)** | AWS's supported distribution of the OpenTelemetry Collector. In Step 9 it runs as a sidecar and sends Kong's traces to X-Ray and metrics to CloudWatch. |
| **ACM (AWS Certificate Manager)** | AWS service that issues and renews TLS certificates. Step 1 issues a wildcard certificate that the NLB uses for HTTPS. |
| **Agent** | A program that uses an LLM to decide what to do, often calling tools or other agents to finish a task. |
| **Agent Card** | A JSON document an A2A agent publishes at `/.well-known/agent-card.json`, describing its name, skills and endpoint. Kong rewrites its URLs to point at the gateway. |
| **Agent Gateway** | The part of Kong AI Gateway that handles agent-to-agent (A2A) traffic, through **AI Agent** entities. |
| **AgentCore (Amazon Bedrock AgentCore)** | AWS's managed platform for agents. **AgentCore Runtime** hosts agents and MCP servers, **AgentCore Gateway** exposes tools over MCP, and **AgentCore Identity** manages credentials. Step 4 deploys an agent to AgentCore Runtime with the **AgentCore CLI** (`agentcore`). |
| **AI Agent** | Kong AI Gateway entity that publishes an agent at a route (`/a2a` here). It can sign upstream calls with SigV4 (`upstream.auth.type: aws`). |
| **AI Consumer** | Kong AI Gateway's record of who is calling (an app, agent or user). Step 3 maps each Kong Identity client to one, so analytics and limits can name the caller. |
| **AI Gateway (Kong AI Gateway)** | Kong's gateway for AI traffic, with its own runtime (`kong/kong-ai-gateway`, version 2.x) and configuration model. It has three logical parts: the LLM Gateway, the MCP Gateway and the Agent Gateway. In Konnect, an **AI Gateway** is also the control plane object that holds its configuration. |
| **AI MCP Server** | Kong AI Gateway entity that serves MCP. In `conversion-listener` mode (Step 5) Kong turns REST endpoints into tools and serves them itself. Other modes proxy or combine existing MCP servers. |
| **AI Model / Model Provider** | Kong AI Gateway entities for the LLM Gateway. A **Model Provider** holds how to reach and authenticate to a provider (Bedrock with the task role, here). An **AI Model** is the endpoint clients call, with one or more provider targets. |
| **AI Policy** | A reusable rule attached to a model, consumer or group, or applied globally. This guide uses `ai-aws-guardrails` (Bedrock Guardrails) and `ai-rate-limiting-advanced` (token limits). |
| **ALB / NLB** | Application Load Balancer / Network Load Balancer, AWS's managed load balancers. This guide uses an **NLB** in front of Kong. |
| **Auth strategy** | Kong AI Gateway entity that authenticates callers. Step 3's `kong-identity-oidc` strategy (type `openid-connect`) validates Kong Identity tokens. Models, agents and MCP servers list it under `access.auth_strategies`. |
| **awscurl** | A `curl`-like tool that signs requests with your AWS credentials (SigV4). Step 4 uses it to call the AgentCore runtime directly. |
| **CLI** | Command-line interface: a tool you run by typing commands in a terminal. |
| **Client credentials grant** | An OAuth2 flow for machine-to-machine access: a client trades its ID and secret for an access token. Every caller in this guide uses it. |
| **CloudFormation (AWS CloudFormation)** | AWS's infrastructure-as-code service. The guide's AWS resources come from two templates in [`infra/`](../infra/). |
| **CloudWatch (Amazon CloudWatch)** | AWS's logs, metrics and alarms service. Kong's task logs and AgentCore's runtime logs go here. |
| **Cognito (Amazon Cognito)** | AWS's managed user directory and OAuth2/OIDC provider. An alternative to Kong Identity as the token issuer. |
| **Control plane** | Where gateway configuration is defined and managed. Here it's the **Konnect AI Gateway**. It doesn't handle your AI traffic. |
| **Converse API** | Bedrock's model-independent chat API. Kong translates OpenAI-format requests to it. |
| **CP / DP** | Short for control plane / data plane. |
| **Data plane** | The part of the gateway that handles traffic. Here it's the `kong/kong-ai-gateway` container running as ECS tasks on Fargate. |
| **Data plane certificate** | The client certificate a data plane presents (mTLS) when it connects to Konnect. Registered in Konnect in Step 2; its key stays in Secrets Manager. |
| **ECS (Amazon Elastic Container Service)** | AWS's container orchestrator. A **service** keeps a number of **tasks** (running containers) healthy and registered with the load balancer. |
| **EMF (Embedded Metric Format)** | A JSON log format that CloudWatch turns into metrics. The ADOT collector writes Kong's metrics this way in Step 9. |
| **ElastiCache / MemoryDB** | AWS's managed Redis-compatible services. Optional here, for shared rate-limit counters and semantic caching. |
| **Fargate (AWS Fargate)** | Serverless compute for ECS: you run tasks without managing servers. |
| **FinOps** | The practice of managing and attributing cloud spend. |
| **Guardrails (Amazon Bedrock Guardrails)** | AWS service that checks prompts and responses for harmful content, denied topics, PII and more. Its standalone **ApplyGuardrail** API is what Kong calls in Step 6. |
| **Inventory API** | The small REST API (three products, four orders) that runs as a sidecar in each Fargate task on `127.0.0.1:8081`. Step 5 turns it into MCP tools, and the Step 7 agent answers questions from it. |
| **Hosted zone** | A Route 53 container for the DNS records of one domain. |
| **IAM (AWS Identity and Access Management)** | AWS's permission system. Kong's AWS access in this guide is defined entirely by the ECS **task role**'s policy. |
| **IdP (Identity Provider)** | A service that issues identity tokens. Kong Identity is the IdP here. |
| **Inference profile** | A Bedrock identifier that routes a model across several regions, such as `us.amazon.nova-micro-v1:0`. |
| **JSON-RPC** | A simple request/response format in JSON (`method`, `params`, `id`). Both MCP and A2A use it. |
| **JWT (JSON Web Token)** | A signed token format for access tokens. Kong Identity issues JWTs. Kong validates them, and `jwt-cli` decodes them. |
| **Kong Identity** | Kong's OAuth2 authorization server, built into Konnect. Issues the tokens every endpoint in this guide requires. Declared in kongctl in Step 3. |
| **Kong Konnect** | Kong's SaaS platform: AI Gateway control planes, Kong Identity, analytics and more. |
| **kongctl** | Kong's CLI for Konnect. You describe resources in YAML files; `kongctl apply` creates or updates them (never deletes), `kongctl sync` also deletes what's no longer declared, and `kongctl delete -f` removes what the files declare. |
| **LLM (Large Language Model)** | A model that generates text, such as Amazon Nova or Anthropic Claude on Bedrock. |
| **LLM Gateway** | The part of Kong AI Gateway that handles model traffic, through **AI Models** and **Model Providers**. Step 6 configures it. |
| **MCP (Model Context Protocol)** | An open protocol for describing tools and data sources so that LLMs and agents can discover and call them in a standard way. See [modelcontextprotocol.io](https://modelcontextprotocol.io/). |
| **MCP Gateway** | The part of Kong AI Gateway that handles MCP traffic, through **AI MCP Servers**. Step 5 configures it. |
| **MCP server / MCP tool** | An MCP server publishes one or more tools (functions an agent can call). Clients **initialize** a session, **list** the tools (`tools/list`) and **call** one (`tools/call`). In Step 5, Kong is the MCP server. |
| **MCP session ID** | An identifier returned in the `Mcp-Session-Id` header when a client initializes, and sent back on later requests. With client-side sessions, Kong encrypts the session state into it. |
| **mTLS** | Mutual TLS: both sides present certificates. The Kong data plane uses it to connect to Konnect. |
| **NAT gateway** | Lets resources in private subnets reach the internet (Konnect, AWS APIs) without being reachable from it. |
| **Namespace (kongctl)** | A label kongctl puts on the resources it manages. This guide uses `kong-aws-guidance`, so its commands never touch other resources in your Konnect organization. |
| **OAuth2 / OIDC (OpenID Connect)** | Standards for issuing and checking access tokens. Kong's `openid-connect` auth strategy checks Kong Identity tokens. |
| **OTel (OpenTelemetry)** | An open standard for traces, metrics and logs. Kong's OpenTelemetry AI Policy exports spans and metrics following the GenAI semantic conventions (`gen_ai.*`); Step 9 sends them to AWS through ADOT. |
| **PAT (Personal Access Token)** | A token you generate in Konnect so that kongctl and `curl` can call Konnect APIs as you. |
| **PII** | Personally identifiable information. |
| **Route 53 (Amazon Route 53)** | AWS's DNS and domain registration service. |
| **SAT (System Account Token)** | A Konnect token owned by a system account rather than a person. An alternative to a PAT, and the better choice for CI. |
| **Secrets Manager (AWS Secrets Manager)** | AWS service for storing and rotating credentials. Holds the data plane certificate and key. |
| **Rate limiting** | Capping how much a caller may do in a window. Step 6 limits tokens on the model (`ai-rate-limiting-advanced`); Step 8 limits requests on the agent (`rate-limiting`). Over the limit, Kong answers `429`. |
| **SigV4** | AWS Signature Version 4, the way requests to AWS APIs are signed with IAM credentials. Kong signs its calls to Bedrock and AgentCore with SigV4, using the task role. |
| **Strands** | An open-source agent SDK from AWS. The AgentCore CLI's default template uses it, and so does the Step 7 inventory agent. |
| **Streamable HTTP** | The MCP transport that runs over ordinary HTTP POST requests, with optional `text/event-stream` responses. Step 5's `/mcp` endpoint uses it. |
| **Task role / task execution role (ECS)** | Two IAM roles on an ECS task. The **task execution role** lets ECS pull the image, read secrets and write logs. The **task role** is what the containers use for AWS calls: here, Kong's SigV4 identity. |
| **TLS** | Transport Layer Security, the "S" in HTTPS. |
| **Token (LLM)** | A chunk of text that models count for limits and billing. Not the same as an access token. |
| **uv** | A fast Python package and environment manager, used to run the sample agents. |
| **VPC** | Virtual Private Cloud, your isolated network in AWS. |
| **X-Ray (AWS X-Ray)** | AWS's distributed tracing service, part of CloudWatch. Step 9 sends one trace per request through Kong there. |
| **WAF (AWS WAF)** | AWS's web application firewall. |
