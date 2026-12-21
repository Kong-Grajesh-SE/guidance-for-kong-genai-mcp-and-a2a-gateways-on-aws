# Known issues

These are open issues to resolve before this guide is used in production or on stage. Back to the [README](../README.md).

## Status of this version

This version moves the guide from Kong Gateway 3.14 plugins on EKS to **Kong AI Gateway 2.4.1 on Amazon ECS with AWS Fargate**, configured with **kongctl 1.33**. It has **not yet been run end to end**.

What has been checked so far:

| Check | Result |
|---|---|
| Both CloudFormation templates, with `cfn-lint` 1.64 for `us-west-2` | No errors or warnings |
| The Step 7 dashboard JSON and the ADOT collector config embedded in the template, rendered as CloudFormation would | Valid JSON and valid YAML |
| Every kongctl resource, against kongctl 1.33's own JSON Schemas (`scripts/validate-config.sh`) | All 12 resources valid |
| Every AI Policy's `config` (guardrail, rate limit, OpenTelemetry), against the policy's reference schema in Kong's 2.4 docs | No unknown keys or bad enum values, no missing required fields |
| `scripts/verify.sh` and the shell snippets | `bash -n` syntax check |
| `code/a2a/client_1.py` | Compiles; fails cleanly when variables are missing |
| The AgentCore part of Step 4 | Unchanged from the November 2026 tested run (AgentCore CLI 1.1.0, `a2a-sdk` 1.3.1) |

The validator was also tested against deliberately broken files, and caught a misspelled field, a bad enum value and an unknown policy key.

## Verify on the first live run

These follow Kong's documentation but have no worked example for this exact setup. Check them first. Each lists a fallback.

1. **Kong picks up the ECS task role from the AWS default credential chain.** The Bedrock provider, the AgentCore agent and the guardrail policy all use `auth.type: aws` (or no keys) without access keys. Kong documents "the default AWS credentials provider chain" but doesn't name ECS container credentials (`AWS_CONTAINER_CREDENTIALS_RELATIVE_URI`).
   - **Test:** Step 4's call through Kong. A `403` naming no role, or a credentials error in Kong's log, means the chain didn't see the task role.
   - **Fallback:** ask Kong support how AI Gateway 2.4 reads ECS container credentials. Don't fall back to static keys for an event build.
2. **The SigV4 signing service for the AgentCore agent.** Kong's docs say MCP servers sign as `bedrock-agentcore` by default, and name AgentCore Runtime as an Agent use case, but don't say how the service name is derived for agents. **Test:** Step 4's call through Kong. `InvalidSignatureException` points here.
3. **The Agent Card through Kong.** Kong documents rewriting the card's URLs to the gateway, but not with AgentCore's `/invocations` path. **Test:** `verify.sh`'s card check.
4. **The Kong Identity client secret capture.** kongctl writes the secret to `--secret-output-dir`, but its file layout isn't documented. Step 3's `jq` expression assumes JSON with a `client_secret` field, and tells you what to do if it's empty. **Fix Step 3 with the real layout after the first run.**
5. **`/status/ready` as the NLB health check.** Kong documents it for data planes: `200` once a configuration is loaded. If the stack's service never stabilizes although Konnect shows the nodes connected, switch the target group to `/status` (liveness) and investigate.
6. **The A2A wire format through Kong.** AI Gateway 2.0 moved to the A2A 1.0 wire format. The guide sends A2A 1.0 (`SendMessage`), and `server_1.py` keeps 0.3 compatibility. If the call through Kong fails while the direct `awscurl` call works, compare the two with `logging.payloads: true` on the agent.
7. **Step 7: X-Ray and Kong's trace IDs.** Kong generates W3C trace IDs, and the ADOT `awsxray` exporter sends them to X-Ray, which accepts W3C IDs. If the collector logs invalid trace ID errors, export traces to X-Ray's OTLP endpoint instead (CloudWatch Transaction Search), or set `propagation.default_format: aws` on the policy.
8. **Step 7: metric names and dashboard widgets.** The dashboard searches for the metric names in Kong's GenAI metrics reference (`gen_ai.client.token.usage`, `kong.gen_ai.a2a.request.count` and others). Compare them with `aws cloudwatch list-metrics --namespace KongAIGateway` on the first run, and adjust the `SEARCH()` expressions if they differ.
9. **The guardrail's rejection response.** `verify.sh` treats any 4xx (other than 401 and 429) on the investment-advice prompt as "blocked". Record the actual status and body, and tighten the check.

## Design

10. **The token limit counts per task.** `ai-rate-limiting-advanced` uses the `local` strategy, so with two Fargate tasks the effective limit is up to twice the configured one. For exact shared limits, add ElastiCache or MemoryDB and set `strategy: redis`.
11. **One NAT gateway.** The foundation stack uses one NAT gateway to keep costs down, so losing its Availability Zone cuts both tasks off from Konnect and AWS APIs. Traffic keeps flowing on the last configuration, but nothing updates. Use one NAT gateway per AZ, or VPC endpoints for Bedrock, Bedrock AgentCore, Secrets Manager, ECR and CloudWatch Logs, in production.
12. **Dollar budgets aren't configured.** Konnect AI cost management budgets need Kong Identity Principals on the auth strategy. Step 6 describes them under **Go further**.

## Security and privacy

13. **The task role uses wildcards.** It allows any foundation model and inference profile, and any guardrail and AgentCore runtime, in this account and region. Narrow it to the model, guardrail and runtime ARNs you use.
14. **The NLB is internet-facing.** Ingress is limited to `AllowedIngressCidr`, which is your IP by default, and every endpoint requires a token. For private use, make the NLB internal. An NLB can't have AWS WAF; for WAF, put CloudFront or an ALB in front.
15. **The MCP session secret is readable in Konnect.** `config.server.session.client.secrets` isn't a write-only field, so it can be read back through the Konnect API. Use a Konnect vault reference in production.
16. **The data plane certificate is self-signed, for 3 years.** Plan rotation: register a new certificate alongside the old one, update the secret, force a new ECS deployment, then remove the old certificate.
17. **Local secrets.** `$WORKDIR` holds the data plane key, the client secret and `env.sh`. It's outside the repo and `chmod 700`, but it's still a folder on a laptop. Delete it after the event (see [teardown](teardown.md)).
18. **Use a System Account Token for automation.** The guide uses a Personal Access Token. For CI, or for a shared event laptop, use a Konnect System Account Token with access to just this AI Gateway and auth server.

## Missing or incomplete content

19. **Not deployed:**
    - a second model provider with failover
    - semantic caching
    - proxying an AgentCore Gateway MCP server (`upstream-server` with SigV4)
    - RFC 9728 OAuth metadata for MCP clients

    Each is described in the relevant step's **Go further** section.
20. **Docker Hub pull limits.** The Kong and echo API images come from Docker Hub, which rate-limits anonymous pulls per IP. All tasks pull through one NAT gateway address. For an event, mirror both images to Amazon ECR, or add Docker Hub credentials to the task definition.
21. **The AgentCore teardown** (`agentcore remove all`, then `deploy`) hasn't been re-run with the single-runtime project.

## Commands that may trip readers up

22. **Python version.** The Python setup in [code/a2a/python-a2a-sdk-install.md](../code/a2a/python-a2a-sdk-install.md) uses Python 3.13, while `agentcore.json` sets `"runtimeVersion": "PYTHON_3_14"`.
23. **kongctl outside the US region.** kongctl defaults to `https://us.api.konghq.com`. Organizations in another region need `--base-url` or a profile setting.
24. **Company `kongctl` wrappers or profiles** may override `KONGCTL_DEFAULT_KONNECT_PAT`. Check with `kongctl get ai-gateways` before Step 2.

## Resolved by the move to AI Gateway 2.x on Fargate

For reference, these issues from the 3.14 version no longer apply:

| Before | Now |
|---|---|
| Kong couldn't sign requests to AgentCore with IAM, so a second, JWT-authorized runtime was needed | Kong signs with SigV4 using the task role; one IAM-only runtime |
| `/a2a` was open at the gateway between Steps 3 and 5 | Identity is set up in Step 3, before anything is published |
| `/mcp` had no authentication | It requires a Kong Identity token |
| The client secret was stored in a plugin config | The auth strategy validates JWTs with Kong Identity's public keys; no client secret on the gateway |
| `deck gateway reset -f` in Step 3 deleted later steps' configuration | `kongctl apply` only creates and updates, within one namespace |
| The IAM policy was broad and unused | The task role is scoped to this account and region, and used by Steps 4 and 6 |
| TLS 1.2 policy, and plain HTTP on port 80 | TLS 1.3 policy; no port 80 listener |
| `client_1.py` sent no token and hard-coded a domain | It gets a token and reads the domain from the environment |
| No LLM Gateway, Guardrails or Secrets Manager steps | Step 6 (Bedrock, Guardrails, token limits); Step 2 uses Secrets Manager |
| Kong metrics to CloudWatch were in the architecture but not deployed | Step 7: OpenTelemetry → ADOT → X-Ray traces, CloudWatch metrics and a dashboard |
| Single data plane pod; NLB zones without a pod dropped connections | Two tasks across two AZs, with cross-zone load balancing |
| `.DS_Store` files tracked in `images/` | Removed, and a `.gitignore` added |
