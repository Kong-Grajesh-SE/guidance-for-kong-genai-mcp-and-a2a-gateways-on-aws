# Known issues

These are open issues to resolve before this guide is used in production or on stage. Back to the [README](../README.md).

## Status of this version

This is the **Amazon ECS on AWS Fargate** version of the Kong AI Gateway 2.x guide. Its Kong configuration follows the **EKS version** on the [`ai-gateway-v2`](../../../tree/ai-gateway-v2) branch, which was run step by step in November 2026 with:

- Kong Operator `2.4.0` and the `kong/kong-ai-gateway:2.3.1` data plane
- kongctl `1.28.4`, AgentCore CLI `1.1.0` and `a2a-sdk` `1.3.1`
- Strands `1.57` and `bedrock-agentcore` `1.24`

**This Fargate version has not yet been run end to end.**

### Already proven on the EKS version

These use the same Kong entities and settings here:

- **Kong signs calls to AgentCore with SigV4 from the AWS default credential chain** (`upstream.auth.type: aws`, no keys). On EKS the chain read Pod Identity credentials; on Fargate it reads the ECS task role through the same container-credentials mechanism.
- **The same chain signs Bedrock calls** for the model (`auth.type: aws`).
- **Kong Identity with an `openid-connect` auth strategy in introspection mode** protects the agent, the MCP server and the model. The MCP server references the strategy by name; the agent and the model by `!ref`.
- **The MCP `conversion-listener`** turns the inventory API into `check_inventory` and `list_orders`. The names use underscores because Nova fails on hyphens.
- **Nova Micro through `/v1`**, in the OpenAI format.
- **The Step 7 Strands agent** answers through `/a2a` by calling `/v1` and `/mcp` through Kong. It used A2A 0.3 `message/send` and `temperature` 0.

### Checked offline for this version

| Check | Result |
|---|---|
| Both CloudFormation templates, with `cfn-lint` 1.64 for `us-west-2` | No errors or warnings |
| The Step 9 dashboard JSON and ADOT collector config, and the inventory API code, all embedded in the template | Rendered as CloudFormation would; valid JSON, valid YAML, and the inventory API ran and answered correctly |
| Every kongctl resource, against kongctl 1.33's own JSON Schemas (`scripts/validate-config.sh`) | All 13 resources valid |
| Every AI Policy's `config` (guardrail, token limit, request limit, OpenTelemetry), against the policy's reference schema in Kong's 2.4 docs | No unknown keys or bad enum values, no missing required fields |
| `verify.sh`'s agent check and `client_1.py`, against the real stub agent run locally | Both parse its `message/send` response correctly |
| `scripts/*.sh` | `bash -n` syntax check |

The validator was also tested against deliberately broken files, and caught a misspelled field, a bad enum value and an unknown policy key.

## Verify on the first live run

These differ from the tested EKS version, or weren't tested there. Check them first. Each lists a fallback.

1. **The ECS task role through the default credential chain.** Proven on EKS Pod Identity, and ECS task roles use the same container-credentials mechanism. If Step 4's call through Kong returns a `403` naming no role, or Kong logs a credentials error, ask Kong support how AI Gateway 2.4 reads ECS container credentials. Don't fall back to static keys for an event build.
2. **Image `2.4.1` instead of the tested `2.3.1`.** 2.4 includes breaking changes (MCP route names, `access-policy-engine` fields, pricing partials) that this configuration doesn't use. If something that EKS proved fails here, try `KongImage=kong/kong-ai-gateway:2.3.1` on Step 2's stack.
3. **The Kong Identity client secret capture.** kongctl writes the secret to `--secret-output-dir`, but its file layout isn't documented, and the EKS version created the client with the Konnect API instead. Step 3 gives the API path as a fallback. **Fix Step 3 with the real layout after the first run.**
4. **`/status/ready` as the NLB health check.** Kong documents it for data planes: `200` once a configuration is loaded. If the stack's service never stabilizes although Konnect shows the nodes connected, switch the target group to `/status` (liveness) and investigate.
5. **Consumer mapping with introspection.** The EKS version had no AI Consumer. This version maps the introspected `client_id` to `demo-agent` (`consumer_by: custom_id`), with `consumer_optional: true`, so a valid token works even if the mapping finds nothing. Check that Konnect attributes requests to `demo-agent`. If it doesn't, the rest still works, and Step 8 counts per IP instead.
6. **Step 8's conditional global policy.** Neither version has tested a request limit on `/a2a`. Kong's A2A guide attaches the policy to the agent; this version uses a global policy with a CEL `condition` on `http.path`. Step 8 gives the attach-to-agent fallback.
7. **Client-side MCP sessions across two tasks.** The EKS version ran one replica. With two Fargate tasks, `session.strategy: client` should let either task serve any call. If MCP calls fail with unknown-session errors, set `DesiredCount=1` on Step 2's stack while you investigate.
8. **Step 9: X-Ray and Kong's trace IDs.** Kong generates W3C trace IDs, and the ADOT `awsxray` exporter sends them to X-Ray, which accepts W3C IDs. If the collector logs invalid trace ID errors, export traces to X-Ray's OTLP endpoint instead (CloudWatch Transaction Search), or set `propagation.default_format: aws` on the policy.
9. **Step 9: metric names and dashboard widgets.** The dashboard searches for the metric names in Kong's GenAI metrics reference. Compare them with `aws cloudwatch list-metrics --namespace KongAIGateway`, and adjust the `SEARCH()` expressions if they differ.
10. **The guardrail's rejection response.** `verify.sh` treats any 4xx (other than 401 and 429) on the investment-advice prompt as "blocked". Record the actual status and body, and tighten the check.

## Design

11. **Rate limits count per task.** Step 6's token limit and Step 8's request limit use the `local` strategy, so with two Fargate tasks the effective limits are up to twice the configured ones. For exact shared limits, add ElastiCache or MemoryDB and use `redis`.
12. **The gateway is open to the internet from Step 7.** The agent on AgentCore calls Kong's public endpoint, so the NLB allows `0.0.0.0/0`. Every endpoint requires a Kong Identity token, and Step 8 limits the agent. For a private setup, run the agent in AgentCore's VPC mode, make the NLB internal and keep `AllowedIngressCidr` narrow.
13. **One NAT gateway.** The foundation stack uses one NAT gateway to keep costs down, so losing its Availability Zone cuts both tasks off from Konnect and AWS APIs. Traffic keeps flowing on the last configuration, but nothing updates. Use one NAT gateway per AZ, or VPC endpoints for Bedrock, Bedrock AgentCore, Secrets Manager and CloudWatch Logs, in production.
14. **Dollar budgets aren't configured.** Konnect AI cost management budgets need Kong Identity Principals on the auth strategy. Step 6 describes them under **Go further**.
15. **The Step 7 agent shares the `demo-agent` client** with your `curl` commands and scripts. In production, give each agent its own Kong Identity client, so Kong can limit, report on and revoke it separately.

## Security and privacy

16. **The task role uses wildcards.** It allows any foundation model and inference profile, and any guardrail and AgentCore runtime, in this account and region. Narrow it to the model, guardrail and runtime ARNs you use.
17. **The auth strategy holds the client secret** for introspection. It's a write-only `!secret` field: Konnect never returns it, and kongctl never writes it to a plan. Use a Konnect vault reference in production.
18. **The MCP session secret is readable in Konnect.** `config.server.session.client.secrets` isn't a write-only field. Use a Konnect vault reference in production.
19. **The data plane certificate is self-signed, for 3 years.** Plan rotation: register a new certificate alongside the old one, update the secret, force a new ECS deployment, then remove the old certificate.
20. **Local secrets.** `$WORKDIR` holds the data plane key, the client secret and `env.sh`. It's outside the repo and `chmod 700`, but it's still a folder on a laptop. Delete it after the event (see [teardown](teardown.md)).
21. **Use a System Account Token for automation.** The guide uses a Personal Access Token. For CI, or a shared event laptop, use a Konnect System Account Token with access to just this AI Gateway and auth server.

## Missing or incomplete content

22. **Not deployed:**
    - a second model provider with failover
    - semantic caching
    - proxying an AgentCore Gateway MCP server (`upstream-server` with SigV4)
    - RFC 9728 OAuth metadata for MCP clients
    - Kong Identity Principals and budgets

    Each is described in the relevant step's **Go further** section.
23. **Docker Hub pull limits.** The Kong image comes from Docker Hub, which rate-limits anonymous pulls per IP, and all tasks pull through one NAT gateway address. The inventory API and ADOT images come from Amazon ECR Public. For an event, mirror the Kong image to Amazon ECR, or add Docker Hub credentials to the task definition.
24. **The AgentCore teardown** (`agentcore remove all`, then `deploy`) hasn't been re-run with this project.
25. **The Konnect screenshots** in Steps 4 to 6 were captured on the EKS version. The entities and names are the same, so they look the same on Fargate. Replace them after the first Fargate run, along with a gateway Overview screenshot without the Kubernetes labels.

## Commands that may trip readers up

26. **Python version.** The Python setup uses Python 3.13, while `agentcore.json` sets `"runtimeVersion": "PYTHON_3_14"`.
27. **kongctl outside the US region.** kongctl defaults to `https://us.api.konghq.com`. Organizations in another region need `--base-url` or a profile setting.
28. **Company `kongctl` wrappers or profiles** may override `KONGCTL_DEFAULT_KONNECT_PAT`. Check with `kongctl get ai-gateways` before Step 2.
29. **Each step re-applies the earlier kongctl files**, so it needs all their variables. `source $WORKDIR/env.sh` restores them, and each step appends its own.

## Resolved by the move to AI Gateway 2.x

For reference, these issues from the 3.14 plugin version no longer apply:

| Before | Now |
|---|---|
| Kong couldn't sign requests to AgentCore with IAM, so a second, JWT-authorized runtime was needed | Kong signs with SigV4 using its AWS role; one IAM-only runtime (proven on EKS) |
| `/a2a` was open at the gateway between steps | Identity is set up in Step 3, before anything is published |
| `/mcp` had no authentication | It requires a Kong Identity token |
| The client secret was stored in a plugin's readable config | It's a write-only `!secret` in the auth strategy |
| `deck gateway reset -f` in one step deleted later steps' configuration | `kongctl apply` only creates and updates, within one namespace |
| The IAM policy was broad and unused | The task role is scoped to this account and region, and used by Steps 4, 6 and 7 |
| TLS 1.2 policy, and plain HTTP on port 80 | TLS 1.3 policy; no port 80 listener |
| `client_1.py` sent no token and hard-coded a domain | It gets a token, reads the domain from the environment, and works with both agents |
| No LLM Gateway, Guardrails or Secrets Manager steps | Step 6 (Bedrock, Guardrails, token limits); Steps 2 and 7 use Secrets Manager |
| The agent never used the model or tools | Step 7's agent calls both through Kong |
| Kong metrics to CloudWatch were in the architecture but not deployed | Step 9: OpenTelemetry → ADOT → X-Ray traces, CloudWatch metrics and a dashboard |
| Single data plane pod; NLB zones without a pod dropped connections | Two tasks across two AZs, with cross-zone load balancing |
| `.DS_Store` files tracked in `images/` | Removed, and a `.gitignore` added |
