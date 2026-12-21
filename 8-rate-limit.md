# Step 8: Rate limit the agent

[← Step 7](7-agent-model-tools.md) · **Step 8** · [Step 9 (optional) →](9-observability.md)

## Why this step

After Step 7, one call to the agent turns into several model and tool calls, each spending Bedrock tokens. A runaway client, or another agent stuck in a loop, can run up that bill fast. A rate limit at the gateway stops the extra calls at Kong, before they reach AgentCore, Bedrock or your tools, and without touching the agent's code.

Step 6 already limits **tokens** on the model. This step limits **requests** on the agent, and the two work together:

| Limit | Where | Protects against | Step |
|---|---|---|---|
| 2,000 tokens a minute | Model `nova-micro` at `/v1` | Expensive prompts and answers, whoever sends them | 6 |
| 3 requests a minute per caller | Agent at `/a2a` | Callers or agents hammering the agent, each call fanning out into model and tool calls | 8 |

## What it does, in plain English

1. **Declares a rate-limiting AI Policy** ([`config/kongctl/08-rate-limit.yaml`](config/kongctl/08-rate-limit.yaml)) that allows 3 requests a minute per caller.
2. **Applies it to `/a2a` only.** It's a global policy with a condition on the request path, so the model at `/v1` and the tools at `/mcp` aren't counted. That includes the calls the Step 7 agent makes.
3. **Sends 10 requests in a row.** Once a caller is over the limit, Kong answers `429 Too Many Requests` without calling AgentCore.

## Before you start

- Steps 1 to 6 are complete, and their variables are exported (`source $WORKDIR/env.sh`, plus `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT`). Step 7 is optional: the limit works the same on the Step 4 stub.

> **Not yet tested end to end.** The policy follows Kong's [Rate Limiting Policy](https://developer.konghq.com/ai-gateway/policies/rate-limiting/) reference and its [conditional AI Policy execution](https://developer.konghq.com/ai-gateway/entities/ai-policy/#conditional-ai-policy-execution) docs. Kong's own [Rate limit A2A traffic](https://developer.konghq.com/ai-gateway/rate-limit-a2a-traffic/) guide attaches the policy to the agent instead. If the condition doesn't match on your first run, use that approach (see [Common problems](#common-problems)).

---

## Declare the rate limit

```yaml
ai_gateway_policies:
  - ref: a2a-rate-limit
    name: a2a-rate-limit
    type: rate-limiting
    global: true
    condition: 'http.path == "/a2a" || http.path == "/a2a/"'
    config:
      minute: 3
      limit_by: consumer
      policy: local
```

- **`global` with a `condition`.** The policy covers the whole gateway, but runs only for requests whose path is `/a2a`. Conditions are [CEL](https://developer.konghq.com/gateway/plugins/expressions/) expressions, and need runtime 2.1 or later.
- **`minute: 3`** is deliberately low, so you can trigger it by hand.
- **`limit_by: consumer`** counts per Kong Identity client, through the AI Consumer mapping from Step 3. If no consumer matches, Kong falls back to counting per client IP.
- **`policy: local`** keeps the count in each data plane task's memory. With two Fargate tasks, a caller can get up to 3 requests through **each** task before the `429`. Use `policy: redis`, with ElastiCache or MemoryDB, for one shared count.

Apply it with the earlier files:

```bash
kongctl apply -f config/kongctl/02-ai-gateway.yaml \
              -f config/kongctl/03b-auth-strategy.yaml \
              -f config/kongctl/04-a2a-agent.yaml \
              -f config/kongctl/05-mcp-server.yaml \
              -f config/kongctl/06-llm-bedrock.yaml \
              -f config/kongctl/08-rate-limit.yaml --auto-approve
```

`apply` creates one AI Policy and changes nothing else. In Konnect, it appears under the gateway's **Policies** tab.

## Hit the limit

Wait about 10 seconds for Konnect to push the configuration. Then send 10 requests in a row, printing each response's status code:

```bash
export TOKEN=$(curl -s -X POST "$ISSUER_URL/oauth/token" -d grant_type=client_credentials \
  -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET -d scope=ai-gateway | jq -r .access_token)
for i in $(seq 1 10); do
  curl -s -o /dev/null -w "request $i: %{http_code}\n" -X POST https://kong-dp.$AWS_DOMAIN/a2a \
    -H "Authorization: Bearer $TOKEN" \
    --json '{"jsonrpc":"2.0","id":"1","method":"message/send","params":{"message":{"kind":"message","messageId":"msg-rl","role":"user","parts":[{"kind":"text","text":"Is KONG-123 in stock?"}]}}}'
done
```

The first few return `200`, then `429`s start. With two tasks counting separately, the first `429` comes somewhere between request 4 and request 7, depending on which task the load balancer picked each time. Requests after the limit come back immediately: Kong refused them without calling AgentCore. With the Step 7 agent, each `200` takes a few seconds, because the agent calls the model and the tools.

Look at a refused response in full:

```bash
curl -si -X POST https://kong-dp.$AWS_DOMAIN/a2a -H "Authorization: Bearer $TOKEN" \
  --json '{"jsonrpc":"2.0","id":"1","method":"message/send","params":{"message":{"kind":"message","messageId":"msg-rl","role":"user","parts":[{"kind":"text","text":"hi"}]}}}' \
  | grep -iE '^HTTP|^ratelimit|^x-ratelimit|^retry-after|message'
```

Expect `HTTP/1.1 429 Too Many Requests`, rate-limit headers such as `RateLimit-Limit: 3`, and the body `{"message":"API rate limit exceeded"}`.

**The model and the tools aren't limited by this policy.** Run any `/v1` or `/mcp` call from Steps 5 and 6 now: it still works. Only `/a2a` is limited.

> **Checkpoint: Kong enforces the limit.** Within 10 requests a minute, `/a2a` starts returning `429` straight from Kong. Wait a minute and run the loop again: the count resets.

## Go further

- **A limit on the tools.** The MCP server has its own per-method and per-tool limits (`rate_limiting.limits` on the AI MCP Server, Step 5).
- **Different limits for different callers.** Put consumers in AI Consumer Groups and attach a policy per group, for example a higher limit for production agents than for test agents.
- **One shared count.** `policy: redis` on this policy, and `strategy: redis` on Step 6's token limit, with ElastiCache or MemoryDB, make the counts exact across tasks.

---

## Verify

Within 10 calls to `/a2a` in a minute, Kong returns `429 Too Many Requests` with `{"message":"API rate limit exceeded"}`. `/v1` and `/mcp` calls in the same minute still succeed. A minute later, `/a2a` calls succeed again.

## Common problems

- **All 10 requests return `200`.** The policy didn't apply to `/a2a`. Check that it exists (`kongctl get ai-gateway policies --gateway-name kong-aws-ai`), and wait 10 seconds after applying. If it exists but never triggers, the condition doesn't match. Attach the policy to the agent instead, as Kong's A2A guide does:
  1. Remove `global` and `condition` from `08-rate-limit.yaml`.
  2. Add `policies: [!ref a2a-rate-limit#name]` to the agent in `04-a2a-agent.yaml`.
  3. Apply the same files again.
- **The `429` comes on the first request.** You already sent requests in the last minute, and they count too. Wait a minute and run the loop again.
- **`/v1` or `/mcp` calls start returning `429` too.** The condition is missing, so the global policy covers everything. Check that `condition` is in the file you applied.
- **Every request returns `401`.** The token expired or wasn't set. Run the `TOKEN=` line again.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-8-rate-limit).

## Tearing this step down

[docs/teardown.md](docs/teardown.md) deletes the policy with the rest of the Kong configuration. To remove only the limit, delete the policy with the Konnect API, as [Step 9's teardown](9-observability.md#tearing-this-step-down) shows for its policy, using the policy name `a2a-rate-limit`.

[← Step 7](7-agent-model-tools.md) · **Step 8** · [Step 9 (optional) →](9-observability.md)
