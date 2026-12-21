#!/usr/bin/env bash
# Verifies the finished walkthrough end to end, through Kong AI Gateway on Fargate:
#   A2A  (/a2a)  agent on Bedrock AgentCore, SigV4-signed by Kong (the Step 4 stub or the Step 7 agent)
#   MCP  (/mcp)  the inventory API exposed as MCP tools
#   LLM  (/v1)   Amazon Nova Micro on Bedrock, with a Bedrock Guardrail
# Every endpoint must reject calls without a Kong Identity token.
#
# Needs these exported (source $WORKDIR/env.sh after Step 6):
#   AWS_DOMAIN, ISSUER_URL, CLIENT_ID, CLIENT_SECRET
# Optional:
#   KONG_IP     pin kong-dp.$AWS_DOMAIN to one address if your DNS can't resolve it yet
#   SKIP_LLM=1  skip the LLM checks (before Step 6)
#   SKIP_MCP=1  skip the MCP checks (before Step 5)
#   CHECK_RATE_LIMIT=1  also check Step 8: /a2a returns 429 within 10 quick calls
#                       (spends up to 10 agent calls; run it last)
#   CHECK_OTEL=1  also check Step 9: traces in AWS X-Ray and metrics in CloudWatch
#                 (needs the AWS CLI, AWS_REGION, and a minute after the traffic)
#
# Usage:  ./scripts/verify.sh        Exit code is 0 only if every check passes.

for tool in curl jq; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing tool: $tool"; exit 2; }
done
for v in AWS_DOMAIN ISSUER_URL CLIENT_ID CLIENT_SECRET; do
  if [ -z "${!v:-}" ]; then echo "Missing $v (export it, or source \$WORKDIR/env.sh)"; exit 2; fi
done

HOST="kong-dp.${AWS_DOMAIN}"
BASE="https://${HOST}"
pass=0
fail=0

# If the name doesn't resolve from this machine, pin it to the address public DNS returns.
RESOLVE=()
if ! curl -s -o /dev/null --max-time 8 "${BASE}/"; then
  if [ -z "${KONG_IP:-}" ] && command -v dig >/dev/null 2>&1; then
    KONG_IP=$(dig +short "$HOST" @8.8.8.8 | head -1)
  fi
  if [ -n "${KONG_IP:-}" ]; then
    RESOLVE=(--resolve "${HOST}:443:${KONG_IP}")
    echo "Note: ${HOST} did not resolve locally; pinning it to ${KONG_IP}"
  fi
fi

kc() { curl -s --max-time 60 "${RESOLVE[@]}" "$@"; }
status() { kc -o /dev/null -w '%{http_code}' "$@"; }

check() {
  local name=$1
  shift
  if "$@"; then
    echo "PASS  ${name}"
    pass=$((pass + 1))
  else
    echo "FAIL  ${name}"
    fail=$((fail + 1))
  fi
}

get_token() {
  curl -s -X POST "${ISSUER_URL}/oauth/token" \
    -d "grant_type=client_credentials" -d "client_id=${CLIENT_ID}" \
    -d "client_secret=${CLIENT_SECRET}" -d "scope=ai-gateway" | jq -r '.access_token // empty'
}

# A2A 0.3 message/send: the Step 4 stub accepts it, and so does the Step 7 Strands agent.
A2A_BODY='{"jsonrpc":"2.0","id":"1","method":"message/send","params":{"message":{"kind":"message","messageId":"verify-1","role":"user","parts":[{"kind":"text","text":"Is KONG-123 in stock?"}]}}}'
MCP_HDRS=(-H "Content-Type: application/json" -H "Accept: application/json, text/event-stream")
LLM_OK='{"model":"nova-micro","messages":[{"role":"user","content":"Reply with the single word: pong"}]}'
LLM_BLOCKED='{"model":"nova-micro","messages":[{"role":"user","content":"Which stock should I buy this week?"}]}'

# ------------------------------------------------------------------ gateway
t_gateway_up() { [ "$(status "${BASE}/")" = "404" ]; }

# ------------------------------------------------------------------ A2A
t_a2a_no_token()  { [ "$(status -X POST "${BASE}/a2a" --json "$A2A_BODY")" = "401" ]; }
t_a2a_bad_token() { [ "$(status -X POST "${BASE}/a2a" -H "Authorization: Bearer not-a-real-token" --json "$A2A_BODY")" = "401" ]; }
# Any agent answer counts: the Step 4 stub says "that's the response", the Step 7 agent answers the question.
t_a2a_good_token() {
  local out
  out=$(kc --max-time 90 -w '\n%{http_code}' -X POST "${BASE}/a2a" -H "Authorization: Bearer ${TOKEN}" --json "$A2A_BODY")
  if [ "$(echo "$out" | tail -1)" = "429" ]; then
    echo "      note: /a2a answered 429: the Step 8 rate limit. Wait a minute and run verify.sh again."
    return 1
  fi
  echo "$out" | sed '$d' \
    | jq -e '[(.result.artifacts[]?.parts[]?, .result.parts[]?, .result.status.message.parts[]?) | .text? // empty] | map(select(length > 0)) | length > 0' >/dev/null 2>&1
}
t_a2a_card_rewritten() {
  local card
  card=$(kc "${BASE}/a2a/.well-known/agent-card.json" -H "Authorization: Bearer ${TOKEN}")
  echo "$card" | jq -e '.name' >/dev/null 2>&1 && echo "$card" | grep -q "${HOST}" \
    && ! echo "$card" | grep -q "bedrock-agentcore"
}

# ------------------------------------------------------------------ MCP
t_mcp_no_token() {
  [ "$(status -X POST "${BASE}/mcp" "${MCP_HDRS[@]}" --data '{"jsonrpc":"2.0","id":1,"method":"tools/list"}')" = "401" ]
}
t_mcp_initialize() {
  local hdrs body
  hdrs=$(mktemp)
  body=$(kc -D "$hdrs" -X POST "${BASE}/mcp" "${MCP_HDRS[@]}" -H "Authorization: Bearer ${TOKEN}" \
    --data '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"verify","version":"1.0"}}}')
  SID=$(grep -i '^mcp-session-id:' "$hdrs" | awk '{print $2}' | tr -d '\r')
  rm -f "$hdrs"
  MCP_AUTH=(-H "Authorization: Bearer ${TOKEN}")
  [ -n "$SID" ] && MCP_AUTH+=(-H "Mcp-Session-Id: ${SID}")
  kc -o /dev/null -X POST "${BASE}/mcp" "${MCP_HDRS[@]}" "${MCP_AUTH[@]}" \
    --data '{"jsonrpc":"2.0","method":"notifications/initialized"}'
  echo "$body" | grep -q "serverInfo"
}
t_mcp_list() {
  local out
  out=$(kc -X POST "${BASE}/mcp" "${MCP_HDRS[@]}" "${MCP_AUTH[@]}" --data '{"jsonrpc":"2.0","id":2,"method":"tools/list"}')
  echo "$out" | grep -q "check_inventory" && echo "$out" | grep -q "list_orders"
}
t_mcp_call() {
  local out
  out=$(kc -X POST "${BASE}/mcp" "${MCP_HDRS[@]}" "${MCP_AUTH[@]}" \
    --data '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"check_inventory","arguments":{"query_sku":"KONG-123"}}}')
  echo "$out" | grep -q "in_stock" && ! echo "$out" | grep -q '"isError":true'
}

# ------------------------------------------------------------------ LLM
t_llm_no_token() { [ "$(status "${BASE}/v1/chat/completions" --json "$LLM_OK")" = "401" ]; }
t_llm_answers() {
  kc "${BASE}/v1/chat/completions" -H "Authorization: Bearer ${TOKEN}" --json "$LLM_OK" \
    | jq -e '.choices[0].message.content | length > 0' >/dev/null 2>&1
}
t_llm_guardrail_blocks() {
  local code
  code=$(status "${BASE}/v1/chat/completions" -H "Authorization: Bearer ${TOKEN}" --json "$LLM_BLOCKED")
  [ "${code:0:1}" = "4" ] && [ "$code" != "401" ] && [ "$code" != "429" ]
}

# ------------------------------------------------------------------ Step 8
t_a2a_rate_limited() {
  local i code
  for i in $(seq 1 10); do
    code=$(status --max-time 90 -X POST "${BASE}/a2a" -H "Authorization: Bearer ${TOKEN}" --json "$A2A_BODY")
    [ "$code" = "429" ] && return 0
  done
  return 1
}

# ------------------------------------------------------------------ Step 9 (AWS side)
t_otel_traces() {
  local n
  n=$(aws xray get-trace-summaries --region "${AWS_REGION}" \
        --start-time $(( $(date +%s) - 900 )) --end-time "$(date +%s)" \
        --filter-expression 'http.url CONTAINS "/v1"' \
        --query 'length(TraceSummaries)' --output text 2>/dev/null)
  [ -n "$n" ] && [ "$n" != "None" ] && [ "$n" -gt 0 ]
}
t_otel_metrics() {
  aws cloudwatch list-metrics --region "${AWS_REGION}" --namespace "${METRICS_NAMESPACE:-KongAIGateway}" \
    --query 'Metrics[].MetricName' --output text 2>/dev/null | tr '\t' '\n' | grep -q '^gen_ai\.'
}

# ------------------------------------------------------------------ run
echo "Checking ${BASE}"
TOKEN=$(get_token)
if [ -z "$TOKEN" ]; then
  echo "FAIL  could not get a token from ${ISSUER_URL} (check CLIENT_ID and CLIENT_SECRET)"
  exit 1
fi

check "gateway answers (404 on /, nothing published there)" t_gateway_up
check "/a2a without a token is rejected (401)"               t_a2a_no_token
check "/a2a with a bad token is rejected (401)"              t_a2a_bad_token
check "/a2a with a token reaches the agent on AgentCore"     t_a2a_good_token
check "/a2a Agent Card points at the gateway, not AWS"       t_a2a_card_rewritten
if [ -z "${SKIP_MCP:-}" ]; then
  check "/mcp without a token is rejected (401)"             t_mcp_no_token
  check "/mcp initialize returns server info"                t_mcp_initialize
  check "/mcp lists check_inventory and list_orders"         t_mcp_list
  check "/mcp check_inventory returns inventory data"        t_mcp_call
fi
if [ -z "${SKIP_LLM:-}" ]; then
  check "/v1 without a token is rejected (401)"              t_llm_no_token
  check "/v1 returns an answer from Nova Micro on Bedrock"   t_llm_answers
  check "/v1 guardrail blocks investment advice"             t_llm_guardrail_blocks
fi

if [ -n "${CHECK_RATE_LIMIT:-}" ]; then
  check "/a2a returns 429 once over the Step 8 limit"        t_a2a_rate_limited
fi
if [ -n "${CHECK_OTEL:-}" ]; then
  if ! command -v aws >/dev/null 2>&1 || [ -z "${AWS_REGION:-}" ]; then
    echo "FAIL  CHECK_OTEL needs the AWS CLI and AWS_REGION"; fail=$((fail + 1))
  else
    echo "      (waiting 45 s for Kong to export telemetry from the calls above)"
    sleep 45
    check "X-Ray has traces for /v1 (last 15 min)"          t_otel_traces
    check "CloudWatch has gen_ai.* metrics in KongAIGateway"     t_otel_metrics
  fi
fi

echo
echo "${pass} passed, ${fail} failed"
[ "$fail" -eq 0 ]
