# Troubleshooting

This page lists common problems by step. Each step doc also has a short **Common problems** section.

Back to the [README](../README.md).

## Before you start: three things that catch everyone

- **Keep your variables.** Later steps rely on variables exported earlier. Step 3 writes most of them to `$WORKDIR/env.sh`, and Steps 4 to 6 append theirs. In a new terminal, run `source $HOME/kong-aws-guide/env.sh` and export `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT` again.
- **Each step re-applies the files before it.** `kongctl apply` resolves every `!env` in every file you pass, so it needs the variables from earlier steps too. An error such as `environment variable AGENTCORE_URL is not set` means a variable is missing, not that the file is wrong.
- **The client secret is shown once.** kongctl writes it to `--secret-output-dir` when it creates the client, and never again. If you lose it, delete the `demo-agent` client in Konnect, re-apply `03a-kong-identity.yaml`, and update `CLIENT_ID`, `KONG_IDENTITY_CLIENT_ID` and `CLIENT_SECRET`. Then re-apply `03b-auth-strategy.yaml`, because the consumer mapping uses the client ID.

## How to see what the data plane is doing

Most gateway problems are explained in Kong's own log:

```bash
aws logs tail /ecs/$PROJECT --region $AWS_REGION --since 10m --log-stream-name-prefix kong | grep -iE "error|warn|crit"
```

And what ECS thinks of the tasks:

```bash
aws ecs describe-services --region $AWS_REGION --cluster $ECS_CLUSTER --services $PROJECT-dp \
  --query 'services[0].{running:runningCount,desired:desiredCount,events:events[:5].message}'
```

What Konnect thinks of the nodes:

```bash
kongctl get ai-gateway nodes --gateway-name kong-aws-ai
```

## Step 1: AWS foundation

### The stack sits on `Certificate`, then rolls back

ACM couldn't validate the domain through DNS. The usual causes:

- The domain isn't delegated to `HOSTED_ZONE_ID`. `dig NS $AWS_DOMAIN @8.8.8.8 +short` must list the same name servers as the zone's delegation set.
- The registration hasn't finished.
- `HOSTED_ZONE_ID` is a private zone.

Delete the rolled-back stack before deploying again.

### `aws cloudformation deploy` fails with `No changes to deploy`

That's success: the stack already matches. Read the outputs as shown in Step 1.

### The domain registration command fails

- The Route 53 Domains API exists only in `us-east-1`, which is why those commands pass `--region us-east-1`.
- Fill in every `<...>` contact placeholder.

## Step 2: AI Gateway on Fargate

### The stack waits on `Service`, then rolls back

The ECS deployment circuit breaker stopped tasks that never became healthy. Read why the last task stopped:

```bash
aws ecs describe-tasks --region $AWS_REGION --cluster $ECS_CLUSTER \
  --tasks $(aws ecs list-tasks --region $AWS_REGION --cluster $ECS_CLUSTER --desired-status STOPPED --query 'taskArns[0]' --output text) \
  --query 'tasks[0].{reason:stoppedReason,containers:containers[].{name:name,reason:reason,exit:exitCode}}'
```

| You see | Cause |
|---|---|
| `ResourceInitializationError` mentioning Secrets Manager | `ClusterCertSecretArn` is wrong, or the private subnets have no route to Secrets Manager (check the NAT gateway). |
| `CannotPullContainerError` | The private subnets can't reach Docker Hub or GHCR (NAT gateway), or the image tag is wrong. |
| Kong exits, and its log mentions the cluster certificate or `KONG_CLUSTER_CERT` | The secret's JSON isn't `{"cert": ..., "key": ...}`. Re-create it with the `jq` command in Step 2. |
| Kong runs but the target never becomes healthy | `/status/ready` stays `503` until the data plane receives a configuration. See the next section. |

### Kong runs, but never gets its configuration

The tasks are up but unhealthy, and `kongctl get ai-gateway nodes` lists nothing. Kong's log will usually show one of these:

- **A TLS handshake failure or `certificate` error with the control plane.** The certificate in Secrets Manager isn't the one registered in Konnect. Re-run Step 2's certificate section, then `kongctl apply` and `put-secret-value`, then force a new deployment: `aws ecs update-service --cluster $ECS_CLUSTER --service $PROJECT-dp --force-new-deployment`.
- **DNS or `connection refused` for the cluster endpoint.** `ClusterControlPlane` or `ClusterTelemetryEndpoint` was empty, or still had `https://` in front. Both must be `host:443`.
- **Timeouts.** The private subnets can't reach the internet. Check the NAT gateway and route table from Step 1.

### `curl` returns 404 "no Route matched with those values"

At the end of Step 2, that's the expected result. Later, it means the configuration for that path didn't reach the data plane. Re-run the step's `kongctl apply` and read its output.

### `curl` hangs and times out

The NLB's security group allows only `AllowedIngressCidr`, which is the IP you deployed from. If your IP changed, update just that parameter; the others keep their current values:

```bash
aws cloudformation deploy --region $AWS_REGION --stack-name $PROJECT-gateway \
  --template-file infra/02-ai-gateway-fargate.yaml --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides AllowedIngressCidr=$(curl -s https://checkip.amazonaws.com)/32
```

### `curl` says "Could not resolve host"

Your resolver hasn't picked up the new record yet. Pin the address until it does:

```bash
export KONG_IP=$(dig +short kong-dp.$AWS_DOMAIN @8.8.8.8 | head -1)
curl --resolve kong-dp.$AWS_DOMAIN:443:$KONG_IP https://kong-dp.$AWS_DOMAIN
```

`scripts/verify.sh` does this for you.

### kongctl says `unauthorized`

`KONGCTL_DEFAULT_KONNECT_PAT` isn't exported, or the PAT expired. If your organization is in a Konnect region other than US, add `--base-url https://<region>.api.konghq.com` to kongctl commands, or set it in your kongctl profile.

## Step 3: Kong Identity

### `CLIENT_SECRET` is empty

The capture file in `$WORKDIR/identity-secrets` has a different layout from the one the `jq` command in Step 3 expects. Open it and copy the secret yourself. If the folder is empty, the client already existed before the apply, so no secret was generated. Delete the client and apply again, or create one with the Konnect API, as Step 3's fallback shows.

### The token request returns `invalid_client`

The client ID and secret don't match. Usually the secret is from an earlier client with the same name.

### Every call with a token returns `401`

The auth strategy introspects each token with Kong Identity, authenticating as the client in `KONG_IDENTITY_CLIENT_ID` and `KONG_IDENTITY_CLIENT_SECRET`.

- **The token expired.** Tokens last 15 minutes. Introspect it by hand: `curl -s -X POST "$INTROSPECTION_URL" -d "token=$TOKEN" -u "$CLIENT_ID:$CLIENT_SECRET"` must return `"active": true`.
- **The strategy's client secret is wrong.** If you recreated the client, its secret changed. Re-export `KONG_IDENTITY_CLIENT_ID` and `KONG_IDENTITY_CLIENT_SECRET`, then re-apply `03b-auth-strategy.yaml`. The secret is write-only, so kongctl only sends it when the strategy is created or when you select it for writing, for example `--write-secret kong-identity-oidc`.
- **The issuer or introspection URL is wrong.** `KONG_IDENTITY_ISSUER` must equal the token's `iss`, and `KONG_IDENTITY_INTROSPECTION_URL` must be `$KONG_IDENTITY_ISSUER/introspect`.
- **Kong's log mentions `ssl_verify` or a certificate.** The strategy sets `ssl_verify: true`, which the EKS version needed on a data plane that verifies upstream TLS. Leave it on.

## Step 4: A2A and AgentCore

### Kong returns `403` from AWS, or an error about credentials

Kong reached AgentCore, but its signature wasn't accepted:

- The message names `kong-aigw-kong-task` and `InvokeAgentRuntime`: the role's policy doesn't cover this runtime. It allows runtimes in the stack's account and region.
- The message names no role, or Kong's log says it couldn't load AWS credentials: Kong didn't pick up the task role from the credential chain. See [known issues](known-issues.md#design).

### `Missing Authentication Token` or `InvalidSignatureException` through Kong

The call reached AgentCore without a valid SigV4 signature. Check `upstream.auth.region` and `AGENTCORE_URL`, then re-apply.

### The runtime crashes with `No module named 'a2a.helpers'`

The AgentCore template pins `a2a-sdk` 0.3. Replace `app/agent/pyproject.toml` as Step 4 shows, then `agentcore deploy` again.

### `agentcore create` says `--defaults` is unknown

Current CLI versions use `--template`. Run `agentcore create --help`.

### `awscurl` returns 403

`awscurl` signs with your local AWS credentials. Make sure they're set and allowed to invoke the runtime.

## Step 5: MCP Gateway

### `tools/call` complains about missing arguments

Kong prefixes each argument with where it goes in the REST call: use `query_sku`, not `sku`.

### Calls after `initialize` are rejected as an unknown session

Re-run the initialize commands. Sessions are encrypted with `MCP_SESSION_SECRET`, so changing it ends every open session.

### `tools/call` returns `502`

Kong couldn't reach the echo API. Check that the `inventory-api` container is running in the task. Kong's log names the error.

## Step 6: LLM Gateway

### `AccessDeniedException` or `403` mentioning `bedrock:InvokeModel`

The task role can't invoke this model or profile. Cross-region inference profiles need permission on the profile and on the foundation model in each region it uses, which the Step 2 policy grants. Anthropic models also need the one-time use-case form in the Bedrock console.

### `ValidationException: The provided model identifier is invalid`

Use an ID from `aws bedrock list-inference-profiles` in `us-west-2`.

### The guardrail never blocks

Check that `GUARDRAIL_ID` and `GUARDRAIL_VERSION` were set when you applied, and that `aws bedrock-runtime apply-guardrail` returns `GUARDRAIL_INTERVENED` on its own.

### The token limit allows about twice the configured tokens

The policy counts per task (`local` strategy), and there are two tasks. See [known issues](known-issues.md).

## Step 7: Agent with model and tools

### The agent's log shows timeouts or connection errors to the gateway

AgentCore calls `https://kong-dp.<your domain>` from AWS-managed addresses. The NLB still allows only your IP. Deploy Step 2's stack with `AllowedIngressCidr=0.0.0.0/0`, as Step 7 shows.

### `AccessDeniedException` from `GetSecretValue` in the agent's log

The runtime's role can't read the secret. Check that `additionalPolicies` in `agentcore.json` lists the policy ARN, then run `agentcore deploy` again.

### The answer is generic, or the numbers are made up

The agent didn't reach the tools.

- A `401` from `/mcp` or `/v1` in the agent's log means the secret holds the wrong client ID or secret. Update it with `put-secret-value`, then redeploy.
- `Model produced invalid sequence as part of ToolUse` comes from Nova: it fails on tool names with hyphens. Keep the underscore names.

### The agent works, but its calls don't show up in Kong's log

Kong runs two tasks, so the agent's calls can land in either log stream. `aws logs tail /ecs/$PROJECT --log-stream-name-prefix kong` shows both.

## Step 8: Rate limit

### All requests to `/a2a` return `200`

The policy didn't apply to `/a2a`.

- Check that it exists: `kongctl get ai-gateway policies --gateway-name kong-aws-ai`.
- Wait 10 seconds after applying, then send more than 6 requests: with two tasks, each counts 3.
- If it still never triggers, the condition doesn't match. Attach the policy to the agent instead, as [Step 8's common problems](../8-rate-limit.md#common-problems) shows.

### `/v1` or `/mcp` return `429` too

The policy has no `condition`, so it covers the whole gateway. Re-apply `08-rate-limit.yaml` as written.

### `verify.sh` fails the agent check with a note about `429`

You ran it within a minute of other `/a2a` calls. Wait a minute.

## Step 9: Observability

### No traces and no metrics

Read the collector's log:

```bash
aws logs tail /ecs/$PROJECT --region $AWS_REGION --since 10m --log-stream-name-prefix adot
```

- **`AccessDenied` for `xray:PutTraceSegments` or `logs:PutLogEvents`.** The stack update with `EnableObservability=true` didn't finish, so the policy isn't on the task role. Check the stack's events.
- **The log is empty.** The running tasks predate the update. Check for three containers per task (Step 9 shows the command), or force a new deployment.
- **The collector exits at start-up with a configuration error.** The `AOT_CONFIG_CONTENT` in the stack was edited and is no longer valid YAML.

### Kong logs errors sending to `localhost:4318`

The OpenTelemetry policy is applied, but no collector is running. Turn observability back on in the stack, or remove the policy (see Step 9's teardown).

### Metrics appear, but no traces

Kong only creates spans when `KONG_TRACING_INSTRUMENTATIONS` is set on the `kong` container, which the stack does with `EnableObservability=true`. Check that the running task definition has it, and that `TracingSamplingRate` isn't `0`.

### X-Ray shows nothing, but the collector log shows spans being exported

Check the X-Ray console in `us-west-2`, and widen the time range: X-Ray can take a minute to index new traces. If the collector logs errors about invalid trace IDs, see [known issues](known-issues.md#verify-on-the-first-live-run).

### The dashboard is empty, but `list-metrics` shows metrics

The dashboard's widgets search for specific metric names. Compare the names from `aws cloudwatch list-metrics --namespace KongAIGateway` with the widget titles, and edit the `SEARCH()` expressions in the stack if Kong reports different names.
