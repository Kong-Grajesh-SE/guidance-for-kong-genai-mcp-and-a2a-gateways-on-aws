"""Generates the guide's architecture and flow diagrams as SVG (Kong dark theme).

Edit a label or a box below, then run from the repo root:
    python3 images/generate_diagrams.py

Writes:
    images/architecture/01-reference-architecture.svg
    images/step4-a2a/01-a2a-flow.svg
    images/step5-mcp/01-mcp-flow.svg
    images/step6-llm/01-llm-flow.svg
    images/step7-agent/01-agent-flow.svg
    images/step9-observability/01-observability-flow.svg
"""

from pathlib import Path
from xml.sax.saxutils import escape

# Kong brand palette (kong-brand-foundations)
BG = "#001408"
LIME = "#CCFF00"
WHITE = "#FFFFFF"
BAY = "#CDD4CB"
G300, G500, G600, G700, G800 = "#B7BDB5", "#858983", "#676B66", "#4A4D49", "#2D2E2C"
GRID = "#313919"
FONT = "'Funnel Sans', system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "'Roboto Mono', ui-monospace, SFMono-Regular, Menlo, monospace"

ROOT = Path(__file__).resolve().parent


class Svg:
    def __init__(self, w, h, title, desc):
        self.w, self.h = w, h
        self.parts = []
        self.title, self.desc = title, desc

    def add(self, s):
        self.parts.append(s)

    # ---------------------------------------------------------------- shapes
    def text(self, x, y, s, size=14, weight=400, fill=WHITE, anchor="start", mono=False, spacing=None, upper=False):
        if upper:
            s = s.upper()
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        fam = MONO if mono else FONT
        self.add(
            f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{ls}>{escape(s)}</text>'
        )

    def label(self, x, y, s, fill=BAY, anchor="start"):
        """Section label: 11px bold uppercase, letter-spaced."""
        self.text(x, y, s, size=11, weight=700, fill=fill, anchor=anchor, spacing="1.2", upper=True)

    def group(self, x, y, w, h, label, stroke=G600, dash=None, fill="none", label_fill=BAY):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1"{d}/>')
        if label:
            self.label(x + 16, y + 22, label, fill=label_fill)

    def node(self, x, y, w, h, title, lines=(), kind="aws", center=True):
        """kind: kong (lime focal), aws (gray), konnect (dark, lime border), client (pill)."""
        if kind == "kong":
            fill, stroke, tfill, sfill, rx = LIME, "none", BG, G800, 6
        elif kind == "konnect":
            fill, stroke, tfill, sfill, rx = BG, LIME, LIME, BAY, 8
        elif kind == "client":
            fill, stroke, tfill, sfill, rx = G700, "none", WHITE, BAY, h / 2
        elif kind == "plain":
            fill, stroke, tfill, sfill, rx = G800, G600, WHITE, BAY, 6
        else:
            fill, stroke, tfill, sfill, rx = G800, G600, WHITE, BAY, 6
        sw = ' stroke-width="1"' if stroke != "none" else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}"{sw}/>')
        n = 1 + len(lines)
        line_h = 17
        top = y + h / 2 - (n - 1) * line_h / 2 + 5
        tx = x + w / 2 if center else x + 14
        anchor = "middle" if center else "start"
        self.text(tx, top, title, size=15, weight=700, fill=tfill, anchor=anchor)
        for i, s in enumerate(lines):
            mono = s.startswith("`")
            s = s.strip("`")
            self.text(tx, top + (i + 1) * line_h, s, size=12 if mono else 13, fill=sfill, anchor=anchor, mono=mono)

    def badge(self, x, y, s, fill=LIME, tfill=BG):
        w = 9 + len(s) * 7.2
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="20" rx="10" fill="{fill}"/>')
        self.text(x + w / 2, y + 14, s, size=11, weight=700, fill=tfill, anchor="middle", spacing="0.6", upper=True)
        return w

    def step(self, x, y, n):
        self.add(f'<circle cx="{x}" cy="{y}" r="12" fill="{LIME}"/>')
        self.text(x, y + 5, str(n), size=13, weight=800, fill=BG, anchor="middle")

    # ---------------------------------------------------------------- connectors
    def path(self, pts, kind="request", label=None, label_at=None, label_anchor="middle"):
        d = "M " + " L ".join(f"{px} {py}" for px, py in pts)
        if kind == "request":
            style = f'stroke="{LIME}" stroke-width="2" marker-end="url(#arrow-lime)"'
        elif kind == "mgmt":
            style = f'stroke="{G500}" stroke-width="1.5" stroke-dasharray="2 5" stroke-linecap="round" marker-end="url(#arrow-gray)"'
        else:  # local / internal
            style = f'stroke="{BAY}" stroke-width="1.5" stroke-dasharray="6 4" marker-end="url(#arrow-bay)"'
        self.add(f'<path d="{d}" fill="none" {style}/>')
        if label:
            lx, ly = label_at
            fill = LIME if kind == "request" else BAY
            self.add(
                f'<rect x="{lx - (len(label) * 3.5 + 6) if label_anchor == "middle" else lx - 4}" y="{ly - 13}" '
                f'width="{len(label) * 7 + 12}" height="18" rx="3" fill="{BG}"/>'
            )
            self.text(lx, ly, label, size=12, weight=700, fill=fill, anchor=label_anchor)

    # ---------------------------------------------------------------- output
    def legend(self, x, y):
        self.path([(x, y), (x + 40, y)], "request")
        self.text(x + 50, y + 4, "Request traffic (prompts, tool calls, agent messages)", size=12, fill=BAY)
        self.path([(x + 420, y), (x + 460, y)], "mgmt")
        self.text(x + 470, y + 4, "Management and telemetry, never prompts or responses", size=12, fill=BAY)

    def save(self, rel):
        grid = (
            f'<pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">'
            f'<path d="M 32 0 L 0 0 0 32" fill="none" stroke="{GRID}" stroke-width="0.5"/></pattern>'
        )
        markers = "".join(
            f'<marker id="arrow-{n}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{c}"/></marker>'
            for n, c in (("lime", LIME), ("gray", G500), ("bay", BAY))
        )
        head = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}" role="img" aria-labelledby="t d">'
            f"<title id=\"t\">{escape(self.title)}</title><desc id=\"d\">{escape(self.desc)}</desc>"
            "<style>@import url('https://fonts.googleapis.com/css2?family=Funnel+Sans:wght@400;700;800&amp;family=Roboto+Mono&amp;display=swap');</style>"
            f"<defs>{grid}{markers}</defs>"
            f'<rect width="{self.w}" height="{self.h}" fill="{BG}"/>'
            f'<rect width="{self.w}" height="{self.h}" fill="url(#grid)" opacity="0.6"/>'
        )
        out = ROOT / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(head + "".join(self.parts) + "</svg>\n")
        print(f"wrote {out.relative_to(ROOT.parent)}")


def header(s, title, subtitle):
    s.text(32, 46, title, size=24, weight=800, fill=WHITE)
    s.text(32, 70, subtitle, size=14, fill=BAY)


# ======================================================================
# 1. Reference architecture
# ======================================================================
def reference_architecture():
    s = Svg(
        1440, 900,
        "Kong AI Gateway on AWS: reference architecture",
        "Apps and agents call https://kong-dp.<domain> with a Kong Identity token. Route 53 resolves it to an "
        "internet-facing NLB that terminates TLS with an ACM certificate. The NLB forwards to Kong AI Gateway 2.4 "
        "running as two Amazon ECS tasks on AWS Fargate in private subnets in two Availability Zones. Each task has "
        "an IAM task role, which Kong uses to sign calls with SigV4 to Amazon Bedrock (models and Guardrails) and to "
        "an agent on Amazon Bedrock AgentCore Runtime, and an inventory-api sidecar that Kong exposes as MCP tools. "
        "AWS Secrets Manager supplies the data plane certificate, CloudWatch receives logs. Kong Konnect hosts the "
        "AI Gateway control plane, Kong Identity and analytics; the tasks connect out to it through a NAT gateway "
        "for configuration and telemetry only.",
    )
    header(s, "Kong AI Gateway on AWS", "LLM, MCP and A2A traffic through one data plane on Amazon ECS with AWS Fargate, managed from Kong Konnect")

    # Konnect (top, outside AWS)
    s.group(500, 96, 700, 112, "Kong Konnect  ·  SaaS control plane", stroke=LIME, label_fill=LIME)
    s.node(520, 128, 200, 64, "AI Gateway", ["models, agents, MCP,", "policies (kongctl)"], kind="konnect")
    s.node(740, 128, 200, 64, "Kong Identity", ["OAuth2 issuer:", "client-credentials tokens"], kind="konnect")
    s.node(960, 128, 220, 64, "Analytics", ["tokens, cost, A2A + MCP", "per consumer"], kind="konnect")

    # Clients (left)
    s.label(32, 250, "Apps and agents")
    clients = [("Agents on AgentCore", 272), ("Apps with an OpenAI SDK", 336), ("Agents outside AWS", 400), ("MCP clients", 464)]
    for name, y in clients:
        s.node(32, y, 200, 44, name, kind="client")
    s.text(32, 540, "Every call carries a", size=12, fill=BAY)
    s.text(32, 556, "Kong Identity token.", size=12, fill=BAY)
    s.text(32, 572, "No caller holds AWS", size=12, fill=BAY)
    s.text(32, 588, "credentials.", size=12, fill=BAY)

    # AWS cloud
    s.group(268, 236, 1140, 600, "AWS Cloud  ·  us-west-2", stroke=G300)
    s.node(300, 430, 150, 52, "Route 53", ["kong-dp.<domain>"])
    s.node(300, 500, 150, 52, "ACM", ["wildcard certificate"])

    # VPC
    s.group(480, 260, 560, 560, "VPC  ·  two Availability Zones", stroke=G600, dash="4 4")
    s.group(500, 296, 520, 92, "Public subnets", stroke=G700)
    s.node(520, 324, 250, 52, "Network Load Balancer", ["HTTPS 443, TLS 1.3"])
    s.node(790, 324, 210, 52, "NAT gateway", ["outbound to Konnect"])

    s.group(500, 404, 520, 400, "Private subnets", stroke=G700)
    s.label(520, 788, "ECS cluster kong-aigw  ·  Fargate")
    for i, (x, az) in enumerate(((520, "AZ a"), (775, "AZ b"))):
        s.group(x, 440, 225, 250, f"Fargate task · {az}", stroke=G600)
        s.node(x + 14, 476, 197, 84, "Kong AI Gateway", ["`kong-ai-gateway:2.4.1`", "data plane"], kind="kong")
        s.node(x + 14, 572, 197, 58, "inventory-api sidecar", ["REST API for MCP tools", "`localhost:8081`"], kind="plain")
        s.node(x + 14, 640, 197, 38, "ADOT collector · Step 9", [], kind="plain")
    s.badge(520, 706, "IAM task role: SigV4 signer")
    s.badge(520, 734, "No access keys anywhere", fill=G700, tfill=WHITE)
    s.node(775, 706, 225, 50, "Secrets Manager", ["data plane mTLS cert"])
    s.node(775, 764, 225, 30, "CloudWatch Logs", [])

    # AWS services (right)
    s.label(1080, 290, "AWS AI services")
    s.node(1080, 312, 300, 72, "Amazon Bedrock", ["Converse API: Nova, Claude, ...", "via the LLM Gateway, /v1"])
    s.node(1080, 400, 300, 56, "Bedrock Guardrails", ["ApplyGuardrail on prompts + replies"])
    s.node(1080, 500, 300, 72, "Bedrock AgentCore Runtime", ["A2A agent, IAM (SigV4) inbound", "via the Agent Gateway, /a2a"])
    s.node(1080, 600, 300, 56, "More MCP servers and APIs", ["AgentCore Gateway, REST, SaaS"], kind="plain")
    s.node(1080, 690, 300, 56, "X-Ray + CloudWatch metrics", ["GenAI traces and metrics (Step 9)"])

    # Request traffic
    s.path([(232, 380), (256, 380), (256, 350), (520, 350)], "request")
    s.text(268, 408, "HTTPS + token", size=12, weight=700, fill=LIME)
    s.path([(700, 376), (700, 476)], "request")
    s.path([(700, 376), (700, 396), (955, 396), (955, 476)], "request")
    # Kong -> AWS services (from right task)
    s.path([(986, 500), (1060, 500), (1060, 348), (1080, 348)], "request")
    s.path([(1060, 428), (1080, 428)], "request")
    s.path([(986, 530), (1080, 530)], "request")
    s.text(1080, 476, "SigV4, signed with the task role, from every task", size=12, weight=700, fill=LIME)
    s.path([(986, 548), (1050, 548), (1050, 628), (1080, 628)], "request")
    # Kong -> sidecar (local)
    s.path([(632, 560), (632, 572)], "local")
    s.path([(887, 560), (887, 572)], "local")
    s.path([(986, 659), (1040, 659), (1040, 718), (1080, 718)], "mgmt")
    # Route53 / ACM to NLB
    s.path([(375, 430), (375, 410), (470, 410), (470, 336), (518, 336)], "mgmt")
    s.path([(450, 526), (466, 526), (466, 366), (518, 366)], "mgmt")
    # Secrets -> task, logs
    s.path([(887, 706), (887, 692)], "mgmt")
    # Kong -> NAT -> Konnect (config + telemetry)
    s.path([(975, 476), (975, 378)], "mgmt")
    s.path([(895, 324), (895, 214)], "mgmt")
    s.text(905, 230, "config down · telemetry up (outbound mTLS)", size=12, weight=700, fill=BAY)

    s.legend(300, 870)
    s.save("architecture/01-reference-architecture.svg")


# ======================================================================
# 2. A2A flow (Step 4)
# ======================================================================
def a2a_flow():
    s = Svg(
        1280, 520,
        "A2A flow: an agent behind Kong's Agent Gateway on Bedrock AgentCore",
        "1: the calling agent gets a client-credentials token from Kong Identity. 2: it calls https://kong-dp.<domain>/a2a "
        "with the token. 3: Kong AI Gateway validates the token with the kong-identity-oidc auth strategy and maps it to the "
        "demo-agent consumer; calls without a valid token get 401 and stop here. 4: Kong signs the request with AWS SigV4 "
        "using its ECS task role and forwards it to the AgentCore Runtime, whose default IAM inbound auth accepts only "
        "signed calls. 5: the agent answers; Kong rewrites the Agent Card URLs to the gateway and records analytics in Konnect.",
    )
    header(s, "Agent Gateway: A2A to Amazon Bedrock AgentCore", "The caller shows an OAuth2 token. Kong shows AWS a SigV4 signature. Neither sees the other's credentials.")

    s.node(40, 210, 220, 96, "Calling agent", ["any runtime, any cloud", "A2A JSON-RPC client"], kind="client")
    s.node(40, 120, 220, 56, "Kong Identity", ["token issuer (Konnect)"], kind="konnect")

    s.group(340, 120, 440, 300, "Kong AI Gateway  ·  Fargate task", stroke=LIME, label_fill=LIME)
    s.node(364, 156, 392, 64, "AI Agent  agentcore-hello", ["`type: a2a   route: /a2a`"], kind="kong")
    s.node(364, 236, 392, 52, "Auth strategy  kong-identity-oidc", ["introspects the token with Kong Identity"], kind="plain")
    s.node(364, 300, 392, 52, "upstream.auth  type: aws", ["SigV4 with the ECS task role, no keys"], kind="plain")
    s.text(560, 398, "No token or a bad token: 401, nothing reaches AWS", size=12, weight=700, fill=BAY, anchor="middle")

    s.group(860, 120, 380, 300, "Amazon Bedrock AgentCore", stroke=G300)
    s.node(884, 156, 332, 64, "AgentCore Runtime", ["default IAM inbound auth", "accepts SigV4-signed calls only"])
    s.node(884, 244, 332, 64, "A2A agent on the runtime", ["Step 4 stub, then Step 7's inventory agent"], kind="plain")
    s.node(884, 332, 332, 52, "CloudWatch Logs", ["runtime logs"])

    s.path([(150, 210), (150, 176)], "request")
    s.step(170, 194, 1)
    s.path([(260, 258), (364, 258)], "request", "Bearer token", (300, 250))
    s.step(312, 278, 2)
    s.step(352, 262, 3)
    s.path([(756, 326), (820, 326), (820, 188), (884, 188)], "request", "SigV4", (842, 180))
    s.step(820, 260, 4)
    s.path([(1050, 220), (1050, 244)], "local")
    s.path([(1050, 308), (1050, 332)], "mgmt")

    s.node(364, 444, 392, 40, "Konnect analytics: A2A request by demo-agent", [], kind="konnect")
    s.path([(560, 420), (560, 444)], "mgmt")
    s.legend(40, 504)
    s.save("step4-a2a/01-a2a-flow.svg")


# ======================================================================
# 3. MCP flow (Step 5)
# ======================================================================
def mcp_flow():
    s = Svg(
        1280, 500,
        "MCP flow: a REST API exposed as MCP tools by Kong",
        "An MCP client calls https://kong-dp.<domain>/mcp with a Kong Identity token over Streamable HTTP: initialize, "
        "tools/list, tools/call. Kong's AI MCP Server inventory-tools, type conversion-listener, checks the token, lists the "
        "tools check_inventory and list_orders it generated from its configuration, and turns each tool call into a REST "
        "request such as GET http://localhost:8081/inventory?sku=KONG-123 to the inventory-api sidecar in the same "
        "Fargate task. Session state is encrypted into the Mcp-Session-Id, so any task can serve any call.",
    )
    header(s, "MCP Gateway: REST API to MCP tools", "No MCP server to write. Kong publishes the tools, checks the caller and makes the REST call.")

    s.node(40, 150, 230, 110, "MCP client", ["agent, IDE or app", "Streamable HTTP", "initialize · tools/list · tools/call"], kind="client")

    s.group(350, 110, 520, 300, "Kong AI Gateway  ·  Fargate task", stroke=LIME, label_fill=LIME)
    s.node(374, 146, 472, 64, "AI MCP Server  inventory-tools", ["`type: conversion-listener   route: /mcp`"], kind="kong")
    s.node(374, 226, 228, 64, "check_inventory", ["`GET /inventory?sku=`"], kind="plain")
    s.node(618, 226, 228, 64, "list_orders", ["`GET /orders?status=`"], kind="plain")
    s.node(374, 306, 472, 44, "Auth strategy kong-identity-oidc  ·  client-side sessions", [], kind="plain")
    s.text(374, 386, "Auth fails: 401. Sessions live in the Mcp-Session-Id, so any task serves any call.", size=12, fill=BAY)
    s.text(640, 446, "tools/call {query_sku: KONG-123}  becomes  GET http://localhost:8081/inventory?sku=KONG-123", size=12, fill=LIME, anchor="middle", mono=True)

    s.node(950, 170, 290, 92, "inventory-api sidecar", ["127.0.0.1:8081 in the same task", "3 products, 4 orders"], kind="plain")
    s.node(950, 290, 290, 64, "Your real APIs", ["change url and tools, apply again"])

    s.path([(270, 205), (374, 205)], "request", "Bearer token", (322, 197))
    s.path([(846, 216), (950, 216)], "request", "REST", (898, 208))
    s.path([(1095, 262), (1095, 290)], "local")
    s.legend(40, 482)
    s.save("step5-mcp/01-mcp-flow.svg")


# ======================================================================
# 4. LLM flow (Step 6)
# ======================================================================
def llm_flow():
    s = Svg(
        1280, 500,
        "LLM flow: Amazon Bedrock behind Kong's LLM Gateway",
        "An app calls https://kong-dp.<domain>/v1/chat/completions in the OpenAI format with model nova-micro and a "
        "Kong Identity token. Kong's AI Model nova-micro checks the token, runs the ai-aws-guardrails policy (Bedrock "
        "ApplyGuardrail) on the prompt and the reply, enforces a 2,000-tokens-per-minute ai-rate-limiting-advanced policy, "
        "translates the call to the Bedrock Converse API and signs it with SigV4 using the ECS task role. Konnect records "
        "tokens and cost per consumer.",
    )
    header(s, "LLM Gateway: Amazon Bedrock with Guardrails and token limits", "One OpenAI-compatible endpoint. Kong signs for Bedrock, so no app needs AWS credentials.")

    s.node(40, 160, 240, 110, "App or agent", ["OpenAI SDK, LangChain,", "Strands, curl", "model: nova-micro"], kind="client")

    s.group(360, 110, 480, 310, "Kong AI Gateway  ·  Fargate task", stroke=LIME, label_fill=LIME)
    s.node(384, 146, 432, 64, "AI Model  nova-micro", ["`formats: openai   route: /v1`"], kind="kong")
    s.node(384, 226, 432, 44, "1  Auth strategy kong-identity-oidc", [], kind="plain", center=False)
    s.node(384, 280, 432, 44, "2  Policy ai-aws-guardrails (prompt and reply)", [], kind="plain", center=False)
    s.node(384, 334, 432, 44, "3  Policy ai-rate-limiting-advanced (tokens)", [], kind="plain", center=False)
    s.text(600, 404, "OpenAI request  becomes  Bedrock Converse, SigV4 with the task role", size=12, fill=BAY, anchor="middle")

    s.group(920, 110, 320, 230, "Amazon Bedrock", stroke=G300)
    s.node(944, 146, 272, 64, "Bedrock model", ["Converse API", "Amazon Nova Micro"])
    s.node(944, 262, 272, 64, "Bedrock Guardrails", ["ApplyGuardrail: deny topics,", "prompt attacks, mask PII"])
    s.node(920, 356, 320, 56, "Konnect analytics", ["tokens + cost per consumer"], kind="konnect")

    s.path([(280, 215), (384, 215)], "request", "Bearer token", (332, 207))
    s.path([(816, 178), (944, 178)], "request", "SigV4", (880, 170))
    s.path([(816, 302), (880, 302), (880, 294), (944, 294)], "request", "SigV4", (880, 286))
    s.path([(816, 356), (868, 356), (868, 384), (920, 384)], "mgmt")
    s.text(600, 446, "Blocked by the guardrail: the model is never called.  Over the token limit: 429, Bedrock is never called.", size=13, weight=700, fill=LIME, anchor="middle")
    s.legend(40, 482)
    s.save("step6-llm/01-llm-flow.svg")


# ======================================================================
# 4b. Agent flow (Step 7)
# ======================================================================
def agent_flow():
    s = Svg(
        1280, 560,
        "Agent flow: an agent on AgentCore that uses the model and tools through Kong",
        "1: a caller sends an A2A question to Kong at /a2a with a Kong Identity token. 2: Kong checks the token and the Step 8 "
        "rate limit, then signs the call with SigV4 to the inventory agent on Bedrock AgentCore. The agent reads its Kong "
        "Identity client secret from AWS Secrets Manager with its own IAM role and gets its own token. 3: it calls Kong's /v1 "
        "endpoint for Amazon Nova Micro, which Kong signs to Bedrock. 4: Nova asks for tools, and the agent calls Kong's /mcp "
        "endpoint; Kong calls the inventory API. 5: the agent calls /v1 again and Nova writes the answer, which returns to the caller.",
    )
    header(s, "Step 7: one question, every hop through Kong", "The agent knows only Kong's URL. Kong checks every hop, signs for AWS, and records it all under one identity.")

    s.node(40, 200, 200, 88, "Caller", ["any app or agent", "/a2a + token"], kind="client")

    s.group(300, 110, 380, 380, "Kong AI Gateway  ·  Fargate", stroke=LIME, label_fill=LIME)
    s.node(324, 146, 332, 58, "AI Agent  agentcore-hello", ["/a2a  ·  rate limit (Step 8)"], kind="kong")
    s.node(324, 236, 332, 58, "AI Model  nova-micro", ["/v1  ·  guardrail + token limit"], kind="kong")
    s.node(324, 326, 332, 58, "AI MCP Server  inventory-tools", ["/mcp  ·  check_inventory, list_orders"], kind="kong")
    s.node(324, 416, 332, 48, "kong-identity-oidc on all three", [], kind="plain")

    s.group(760, 110, 480, 380, "AWS", stroke=G300)
    s.node(784, 146, 260, 76, "AgentCore Runtime", ["inventory agent (Strands)", "IAM inbound auth"])
    s.node(1060, 146, 160, 76, "Secrets Manager", ["agent's client", "secret"])
    s.node(784, 248, 260, 52, "Amazon Bedrock", ["Nova Micro, Converse API"])
    s.node(784, 338, 260, 52, "inventory API", ["sidecar in the Kong task"], kind="plain")

    # 1: caller -> agent route ; 2: Kong -> AgentCore
    s.path([(240, 244), (290, 244), (290, 175), (324, 175)], "request")
    s.path([(656, 175), (784, 175)], "request", "SigV4", (720, 167))
    s.path([(1044, 184), (1060, 184)], "mgmt")
    # 3/5: the agent calls Kong's /v1 and /mcp (lane at x=740)
    s.path([(784, 210), (740, 210), (740, 282), (656, 282)], "request")
    s.path([(740, 282), (740, 372), (656, 372)], "request")
    # Kong -> Bedrock, Kong -> inventory API
    s.path([(656, 252), (700, 252), (700, 262), (784, 262)], "request", "SigV4", (712, 245))
    s.path([(656, 342), (700, 342), (700, 352), (784, 352)], "request", "REST", (712, 335))
    for i, line in enumerate((
        "1  Caller asks the agent at /a2a, with a token",
        "2  Kong signs the call to AgentCore (SigV4)",
        "3  Agent asks nova-micro at /v1 what to do",
        "4  Agent calls the tools at /mcp",
        "5  Agent sends results to /v1; Nova answers",
    )):
        s.text(784, 418 + i * 15, line, size=12, fill=BAY)
    s.text(640, 520, "Asked \u201cIs KONG-456 in stock? And how many orders are pending?\u201d  \u2192  \u201cKONG-456 is out of stock. There are 2 pending orders.\u201d", size=13, weight=700, fill=LIME, anchor="middle")
    s.legend(40, 548)
    s.save("step7-agent/01-agent-flow.svg")


# ======================================================================
# 5. Observability flow (Step 9)
# ======================================================================
def observability_flow():
    s = Svg(
        1280, 520,
        "Observability flow: Kong OpenTelemetry to AWS X-Ray and CloudWatch",
        "A global OpenTelemetry AI Policy makes Kong AI Gateway export a span for every LLM, MCP and A2A request, with "
        "GenAI attributes such as gen_ai.request.model and gen_ai.usage.input_tokens, and metrics such as "
        "gen_ai.client.token.usage and kong.gen_ai.a2a.request.count. Kong sends them over OTLP/HTTP to an ADOT collector "
        "sidecar on localhost:4318 in the same Fargate task. The collector exports traces to AWS X-Ray and metrics, as "
        "Embedded Metric Format logs, to Amazon CloudWatch, signing with the task role. A CloudWatch dashboard shows tokens, "
        "latency, A2A requests, MCP durations and guardrail latency. Konnect analytics keeps working alongside.",
    )
    header(s, "Observability: Kong's GenAI telemetry in AWS X-Ray and CloudWatch", "One OpenTelemetry policy covers every model, tool and agent call. ADOT, in the same task, delivers it to AWS.")

    s.label(40, 128, "Traffic from Steps 4 to 8")
    for i, (name, path) in enumerate((("LLM calls", "/v1"), ("MCP tool calls", "/mcp"), ("A2A agent calls", "/a2a"))):
        s.node(40, 146 + i * 76, 220, 60, name, [f"`{path}`"], kind="client")

    s.group(340, 110, 560, 330, "Fargate task", stroke=LIME, label_fill=LIME)
    s.node(364, 146, 250, 98, "Kong AI Gateway", ["global policy:", "`type: opentelemetry`", "spans + metrics"], kind="kong")
    s.node(364, 264, 250, 64, "Tracing on", ["`KONG_TRACING_INSTRUMENTATIONS=request`"], kind="plain")
    s.node(630, 146, 246, 98, "ADOT collector", ["`aws-otel-collector:v0.51.0`", "OTLP/HTTP on localhost:4318"], kind="plain")
    s.node(630, 264, 246, 64, "Task role", ["X-Ray write, EMF log group only"], kind="plain")
    s.text(620, 380, "gen_ai.request.model · gen_ai.usage.input_tokens · gen_ai.usage.output_tokens", size=12, fill=BAY, anchor="middle", mono=True)
    s.text(620, 400, "gen_ai.client.token.usage · kong.gen_ai.a2a.request.count · mcp.server.operation.duration", size=12, fill=BAY, anchor="middle", mono=True)

    s.group(960, 110, 290, 330, "Amazon CloudWatch", stroke=G300)
    s.node(984, 146, 242, 72, "AWS X-Ray traces", ["one trace per request,", "GenAI attributes"])
    s.node(984, 234, 242, 72, "CloudWatch metrics", ["namespace KongAIGateway", "(Embedded Metric Format)"])
    s.node(984, 322, 242, 72, "Dashboard", ["kong-aigw-ai-traffic"])
    s.node(340, 456, 560, 40, "Konnect analytics keeps working alongside: same requests, per consumer", [], kind="konnect")

    for i in range(3):
        y = 176 + i * 76
        s.path([(260, y), (300, y), (300, 195), (364, 195)], "request")
    s.path([(614, 195), (630, 195)], "local")
    s.path([(876, 182), (984, 182)], "mgmt", "traces", (930, 174))
    s.path([(876, 220), (930, 220), (930, 270), (984, 270)], "mgmt", "metrics", (930, 250))
    s.path([(1105, 306), (1105, 322)], "mgmt")
    s.legend(40, 508)
    s.save("step9-observability/01-observability-flow.svg")


if __name__ == "__main__":
    reference_architecture()
    a2a_flow()
    mcp_flow()
    llm_flow()
    agent_flow()
    observability_flow()
