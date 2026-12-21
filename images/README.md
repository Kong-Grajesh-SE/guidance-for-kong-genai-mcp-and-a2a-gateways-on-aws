# images/

These are the diagrams used by the [README](../README.md), the step docs and the concept docs.

## Conventions

- **`architecture/`** holds diagrams that aren't tied to one step. Each **`step<N>-<topic>/`** folder holds diagrams for one step, where `<N>` matches the step number.
- **Numeric prefixes** (`01-`, `02-`, …) set the order.
- **Lowercase kebab-case**, no spaces.
- Every image has **alt text** describing what it shows, followed by a one-line *italic caption*.
- Diagrams are **SVG**, so they stay sharp on a projector and can be edited as text. Konnect screenshots are PNG.

## Generated diagrams

[`generate_diagrams.py`](generate_diagrams.py) draws the reference architecture and the three flow diagrams in the Kong dark theme: Electric Lime for Kong components and request traffic, gray for AWS services, dotted gray for management traffic. To change a label or a box before an event, edit the script and run it from the repo root:

```bash
python3 images/generate_diagrams.py
```

It needs only Python 3. The SVGs ask for the Funnel Sans and Roboto Mono web fonts. Where a viewer doesn't load web fonts (GitHub, for example), they fall back to the system sans-serif and monospace fonts.

## What's here

| Path | What it shows | Used in |
|---|---|---|
| `architecture/01-reference-architecture.svg` | Reference architecture: NLB, Kong AI Gateway on ECS Fargate in two AZs, task role, Secrets Manager, Bedrock, Guardrails, AgentCore, Konnect (generated) | README, solution overview, concept docs |
| `architecture/10-aws-only-vs-aws-plus-kong.svg` | An AWS-only GenAI stack next to AWS + Kong | README |
| `architecture/11-life-of-a-request.svg` | Numbered path of one A2A request, from client to AgentCore and back | README |
| `step4-a2a/02-konnect-agents.png` | Konnect screenshot: the agent in **AI → Agents** (captured on the EKS version) | [Step 4](../4-a2a-agentcore.md) |
| `step4-a2a/01-a2a-flow.svg` | A2A: Kong Identity token in, SigV4 out to AgentCore (generated) | [Step 4](../4-a2a-agentcore.md), [concepts](../docs/concepts/kong-ai-gateway-and-agentcore.md) |
| `step5-mcp/02-konnect-mcp-servers.png` | Konnect screenshot: the MCP server in **AI → MCP Servers** (captured on the EKS version) | [Step 5](../5-mcp-gateway.md) |
| `step5-mcp/01-mcp-flow.svg` | MCP: REST API turned into MCP tools (generated) | [Step 5](../5-mcp-gateway.md) |
| `step6-llm/02-konnect-observability.png` | Konnect screenshot: AI observability overview with Nova Micro, bedrock, the client and the MCP server (captured on the EKS version) | [Step 6](../6-llm-gateway-bedrock.md) |
| `step6-llm/01-llm-flow.svg` | LLM: OpenAI-compatible endpoint, Bedrock Guardrails, token limit, Bedrock (generated) | [Step 6](../6-llm-gateway-bedrock.md), [concepts](../docs/concepts/llm-gateway-flow.md) |
| `step7-agent/01-agent-flow.svg` | Step 7: one question to the agent, with the agent calling the model and tools back through Kong (generated) | [Step 7](../7-agent-model-tools.md) |
| `step9-observability/01-observability-flow.svg` | OpenTelemetry policy → ADOT sidecar → X-Ray traces, CloudWatch metrics and dashboard (generated) | [Step 7](../9-observability.md) |
