# Step 5: Turn a REST API into MCP tools with Kong's MCP Gateway

[← Step 4](4-a2a-agentcore.md) · **Step 5** · [Step 6 →](6-llm-gateway-bedrock.md)

## Why this step

Agents get useful when they can call tools, and the **Model Context Protocol (MCP)** is the common way to describe and call them. If every agent connects straight to every MCP server, you get a mesh of credentials and no single place to see or limit tool usage.

The MCP Gateway pattern puts Kong between agents and tools. Agents talk MCP to Kong. Kong does two jobs:

- It forwards calls to MCP servers, or turns ordinary REST APIs into MCP tools.
- It applies the same identity, limits and telemetry it applies to LLM and A2A traffic.

Most companies already have plenty of REST APIs, so turning them into MCP tools without writing an MCP server is often the quickest win.

![MCP flow: an agent calls Kong's MCP endpoint with a Kong Identity token; Kong lists the tools it generated from a REST API, and turns each tool call into a REST request](images/step5-mcp/01-mcp-flow.svg)

## What it does, in plain English

1. **Publishes an MCP server on Kong** at `https://kong-dp.<your domain>/mcp` ([`config/kongctl/05-mcp-server.yaml`](config/kongctl/05-mcp-server.yaml)). It's an **AI MCP Server** of type `conversion-listener`, which turns two REST endpoints into two MCP tools: `check_inventory` and `list_orders`.
2. **Protects it with Kong Identity**: the same `kong-identity-oidc` auth strategy as the agent in Step 4.
3. **Calls it like an MCP client would.** You initialize a session, list the tools and call one.

The REST API behind the tools is the `inventory-api` container that already runs beside Kong in each Fargate task (Step 2). It's a tiny Python web server with two endpoints, `/inventory?sku=...` and `/orders?status=...`, three products and four orders: the same data as the EKS version of this guide. It listens only on the task's `127.0.0.1:8081`, so nothing outside the task can reach it. Its answers are specific enough that you can tell when an agent really used a tool, which Step 7 relies on.

## Before you start

- Steps 1 to 4 are complete and the variables from them are exported: `source $WORKDIR/env.sh`, plus `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT`. Each step re-applies the earlier kongctl files, so it needs their variables too, including `AGENTCORE_URL` from Step 4.

---

## How the tools are defined

Each tool in the file maps an MCP tool to one REST call:

```yaml
ai_gateway_mcp_servers:
  - ref: inventory-tools
    type: conversion-listener
    access:
      acl_attribute_type: consumer
      auth_strategies:
        - !ref kong-identity-oidc#name        # same Kong Identity token as /a2a; MCP servers list strategies by name
    config:
      url: http://localhost:8081              # the REST API (inventory-api sidecar)
      route:
        paths: [/mcp]
        strip_path: true
    tools:
      - name: check_inventory
        description: Check how many units of a product are in stock, by SKU.
        method: GET
        path: /mcp/inventory                  # /mcp is stripped, so Kong calls /inventory
        parameters:
          - name: sku
            in: query
            required: true
            schema: { type: string }
```

Tool paths start with `/mcp` because they must match the MCP server's route. `strip_path` removes it before Kong calls the upstream, so `check_inventory` becomes `GET http://localhost:8081/inventory?sku=...`. To expose a real API instead, change `url` and the `tools` list, and apply again.

Tool names use underscores (`check_inventory`, not `check-inventory`). Amazon Nova fails on tool names with hyphens, which the EKS version of this guide found when its agent started calling these tools (Step 7).

## Publish it

The MCP server keeps each client's session **in the session ID itself**, encrypted with a secret you choose (`config.server.session.strategy: client`). Any Fargate task can then serve any call in the session, with no Redis and no sticky load balancing. Generate the secret once and keep it, because changing it ends every open session:

```bash
export MCP_SESSION_SECRET=${MCP_SESSION_SECRET:-$(openssl rand -hex 32)}
echo "export MCP_SESSION_SECRET=$MCP_SESSION_SECRET" >> $WORKDIR/env.sh
```

Apply:

```bash
kongctl apply -f config/kongctl/02-ai-gateway.yaml \
              -f config/kongctl/03b-auth-strategy.yaml \
              -f config/kongctl/04-a2a-agent.yaml \
              -f config/kongctl/05-mcp-server.yaml --auto-approve
```

`apply` adds the MCP server and leaves the Step 4 agent unchanged.

## Call the MCP server

MCP clients talk JSON-RPC over HTTP (the **Streamable HTTP** transport). A client first **initializes** a session, then **lists** the tools, then **calls** one. The commands below do the same with `curl`, so you can see each message. Responses come back as plain JSON or as a short `text/event-stream` message (lines starting with `event:` and `data:`). Both are normal.

Get a fresh token, and set the headers every MCP call sends:

```bash
export TOKEN=$(curl -s -X POST "$ISSUER_URL/oauth/token" \
  -d grant_type=client_credentials -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET \
  -d scope=ai-gateway | jq -r .access_token)
MCP=(-H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream")
```

### 1. Initialize a session

```bash
curl -s -D $WORKDIR/mcp-headers.txt -X POST https://kong-dp.$AWS_DOMAIN/mcp "${MCP[@]}" \
  --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1.0"}}}'

export MCP_SESSION_ID=$(grep -i '^mcp-session-id:' $WORKDIR/mcp-headers.txt | awk '{print $2}' | tr -d '\r')
echo "Session: $MCP_SESSION_ID"
MCP+=(-H "Mcp-Session-Id: $MCP_SESSION_ID")

curl -s -o /dev/null -w '%{http_code}\n' -X POST https://kong-dp.$AWS_DOMAIN/mcp "${MCP[@]}" \
  --data '{"jsonrpc":"2.0","method":"notifications/initialized"}'
```

The first call returns a JSON-RPC `result` with `serverInfo` and `capabilities`. The `notifications/initialized` message completes the handshake and returns `202`.

### 2. List the tools

```bash
curl -s -X POST https://kong-dp.$AWS_DOMAIN/mcp "${MCP[@]}" \
  --data '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
```

The result lists `check_inventory` and `list_orders`, each with its description, annotations and an `inputSchema` built from the `parameters` in the file. This is exactly what an agent sees when it asks Kong which tools exist.

Look at the argument names in each `inputSchema`. Kong prefixes every parameter with where it goes in the REST call, so `sku` (a query parameter) becomes **`query_sku`**, and `status` becomes **`query_status`**. Tool calls must use those names.

### 3. Call a tool

```bash
curl -s -X POST https://kong-dp.$AWS_DOMAIN/mcp "${MCP[@]}" \
  --data '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"check_inventory","arguments":{"query_sku":"KONG-123"}}}'
```

The result's `content` holds the inventory API's answer, with `"isError": false`:

```
{"sku": "KONG-123", "name": "Kong hoodie", "in_stock": 42, "warehouse": "Portland"}
```

The MCP tool call became `GET /inventory?sku=KONG-123` to the REST API, made and logged by Kong. Try `KONG-456` too: it's out of stock, with a restock date.

Try the second tool:

```bash
curl -s -X POST https://kong-dp.$AWS_DOMAIN/mcp "${MCP[@]}" \
  --data '{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"list_orders","arguments":{"query_status":"pending"}}}'
```

It returns the two pending orders, `ORD-1002` and `ORD-1004`.

### 4. Without a token

```bash
curl -si -X POST https://kong-dp.$AWS_DOMAIN/mcp -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  --data '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | head -1
```

`HTTP/1.1 401 Unauthorized`. The tools are as protected as the agent.

In Konnect, the server appears under **AI** → **MCP Servers**, with its two tools:

![Konnect MCP Servers list showing Inventory and Orders Tools (inventory-tools), type Conversion listener, 2 tools](images/step5-mcp/02-konnect-mcp-servers.png)
*The MCP server in Konnect (captured on the EKS version of this guide; the entity is the same).*

## Point a real agent at it

Any MCP client that supports Streamable HTTP and bearer tokens can use `https://kong-dp.<your domain>/mcp` as its server URL. [Step 7](7-agent-model-tools.md) does exactly that, with a Strands agent on AgentCore. Give the client a Kong Identity client ID and secret, or a token-fetching hook, rather than credentials for each tool's backend.

The MCP client in Step 7 also sends `GET /mcp` to look for an optional event stream. Kong answers `405`, which is harmless.

## Go further

The same entity supports more than this step uses:

- **Proxy existing MCP servers**: Kong can front MCP servers you already have, including ones on AgentCore. Use type `passthrough-listener` for a server you expose as is, or `upstream-server` with `upstream.auth.type: aws` to sign calls to an AgentCore-hosted MCP server with the task role.
- **Combine several servers behind one endpoint**: type `listener` with a `sources` list.
- **Per-tool access control**: `tools[].access.acls`, or CEL conditions in `allow_when`.
- **Per-tool rate limits**: the MCP server's `rate_limiting.limits`.
- **OAuth discovery for MCP clients**: `access.metadata` publishes RFC 9728 protected-resource metadata, so clients find Kong Identity on their own.

See [AI MCP Server](https://developer.konghq.com/ai-gateway/entities/ai-mcp-server/) and [MCP access control](https://developer.konghq.com/ai-gateway/mcp-servers/access-control/).

---

## Verify

- `tools/list` with a token returns `check_inventory` and `list_orders`.
- `tools/call` for `check_inventory` with `KONG-123` returns `"in_stock": 42` from the inventory API.
- `tools/list` without a token returns `401`.
- Step 4's `/a2a` call still works.

## Common problems

- **The tool call returns an error about missing arguments.** Use `query_sku`, not `sku` (see [List the tools](#2-list-the-tools)).
- **The tool returns `unknown sku`.** The inventory API knows only `KONG-123`, `KONG-456` and `AWS-789`.
- **Calls after `initialize` are rejected as an invalid or unknown session.** `MCP_SESSION_ID` is empty or from an older session, or `MCP_SESSION_SECRET` changed since the session started. Re-run the initialize commands and rebuild the `MCP` header list.
- **`tools/call` returns `502`.** Kong couldn't reach the inventory API. Check that the `inventory-api` container is running in the task (`aws ecs describe-tasks ... --query 'tasks[0].containers[].{name:name,status:lastStatus}'`).
- **`401` with a token.** The token expired. Fetch a new one and rebuild the `MCP` array.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-5-mcp-gateway).

## Tearing this step down

The MCP server is removed with the rest of the configuration in [docs/teardown.md](docs/teardown.md). Delete `$WORKDIR/mcp-headers.txt` when you're done.

[← Step 4](4-a2a-agentcore.md) · **Step 5** · [Step 6 →](6-llm-gateway-bedrock.md)
