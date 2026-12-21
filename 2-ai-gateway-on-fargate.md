# Step 2: Run Kong AI Gateway on Fargate, managed from Konnect

[← Step 1](1-aws-foundation.md) · **Step 2** · [Step 3 →](3-kong-identity.md)

## Why this step

Kong AI Gateway works in two halves:

- The **control plane** is where you define models, agents, MCP servers and policies. Here it's a **Konnect AI Gateway**, run by Kong as a SaaS service.
- The **data plane** is the proxy that handles traffic. Here it's the `kong/kong-ai-gateway` container running as an **ECS service on Fargate** in your VPC.

The data plane pulls its configuration from Konnect over an outbound, mutually authenticated (mTLS) connection. Prompts, model responses, tool calls and agent messages go through the data plane in your VPC and **do not pass through Konnect**. Konnect receives configuration from you and telemetry from the data plane.

This step is also where AWS IAM enters the picture. Kong never gets AWS access keys. The Fargate task runs with an **IAM task role**, and Kong signs every call to Bedrock and AgentCore with AWS SigV4 using that role's temporary credentials. You audit and revoke that access with the IAM tools you already use.

## What it does, in plain English

1. Creates a **Konnect AI Gateway** named `kong-aws-ai`, declared in a kongctl file.
2. Generates the **data plane certificate**: the public half is registered in Konnect, and the private key goes to **AWS Secrets Manager**.
3. Deploys a CloudFormation stack, [`infra/02-ai-gateway-fargate.yaml`](infra/02-ai-gateway-fargate.yaml), with:
   - two **Fargate tasks** running `kong/kong-ai-gateway:2.4.1` in the private subnets, one per Availability Zone. An `inventory-api` sidecar container in each task is the REST API that Step 5 turns into MCP tools.
   - a **task role** allowing only `bedrock:InvokeModel*`, `bedrock:ApplyGuardrail` and `bedrock-agentcore:InvokeAgentRuntime` in this account. This is the identity Kong signs requests with.
   - an internet-facing **NLB** with your ACM certificate on port 443 (TLS 1.3 policy, no plain-HTTP listener). It health-checks Kong's readiness endpoint.
   - a **Route 53 alias**, `kong-dp.<your domain>`, pointing at the NLB.
4. Checks that the data plane registered with Konnect, and that the gateway answers.

## Before you start

- Step 1 is complete and `AWS_REGION`, `PROJECT`, `WORKDIR`, `AWS_DOMAIN`, `HOSTED_ZONE_ID`, `VPC_ID`, `PUBLIC_SUBNETS`, `PRIVATE_SUBNETS`, `ECS_CLUSTER` and `CERTIFICATE_ARN` are exported.
- [kongctl](https://developer.konghq.com/kongctl/) **1.33 or later** (`kongctl version`).
- A Kong Konnect account. If you don't have one, subscribe to [Kong Konnect on the AWS Marketplace](https://aws.amazon.com/marketplace/pp/prodview-77nhc3l2cn5im). This guide uses the Konnect **US** region, kongctl's default.

> **Who can reach the gateway while you build it.** The stack's `AllowedIngressCidr` parameter controls who can reach port 443. The command below sets it to your current public IP only, which is a good default while you follow the guide. Every endpoint from Step 3 on also requires a Kong Identity token. Step 7 widens it, because the agent on AgentCore calls the gateway from AWS-managed addresses.

---

## Konnect Personal Access Token

kongctl authenticates to Konnect with a Personal Access Token (PAT) or a System Account Token. To create a PAT, open Konnect, click your initials in the upper right, select **Personal Access Tokens**, then **+ Generate Token**. Konnect shows it only once.

```bash
export PAT=<YOUR_PAT>
export KONGCTL_DEFAULT_KONNECT_PAT=$PAT     # kongctl reads the token from here
kongctl get ai-gateways                     # an empty list is fine; an auth error is not
```

## The data plane certificate

The data plane proves who it is to Konnect with a client certificate. Generate a self-signed one in your private working folder. Only its public half goes to Konnect:

```bash
mkdir -p $WORKDIR/dp-cert && cd $WORKDIR/dp-cert
openssl req -new -x509 -nodes -newkey rsa:2048 -days 1095 \
  -subj "/CN=kong-aws-dp/C=US" \
  -keyout tls.key -out tls.crt
chmod 600 tls.key
cd - >/dev/null
export KONG_DP_CERT="$(cat $WORKDIR/dp-cert/tls.crt)"
```

## Create the AI Gateway in Konnect

[`config/kongctl/02-ai-gateway.yaml`](config/kongctl/02-ai-gateway.yaml) declares the `kong-aws-ai` AI Gateway and its data plane certificate. All kongctl files in this guide use the `kong-aws-guidance` namespace, so they never touch other resources in your Konnect organization.

Preview, then apply. Run these from the root of this repo:

```bash
kongctl plan --mode apply -f config/kongctl/02-ai-gateway.yaml
kongctl apply -f config/kongctl/02-ai-gateway.yaml --auto-approve
```

`plan` lists two creates: the AI Gateway and the certificate. `apply` creates them. `apply` only ever creates and updates; it never deletes. Every later step re-applies the files before it, plus its own.

Read the two endpoints the data plane connects to:

```bash
export KONG_CP_ENDPOINT="$(kongctl get ai-gateway kong-aws-ai --output json \
  --jq '.endpoints.configuration | sub("^https://"; "") | sub(":443$"; "")' --jq-raw-output):443"
export KONG_TELEMETRY_ENDPOINT="$(kongctl get ai-gateway kong-aws-ai --output json \
  --jq '.endpoints.telemetry | sub("^https://"; "") | sub(":443$"; "")' --jq-raw-output):443"
echo $KONG_CP_ENDPOINT $KONG_TELEMETRY_ENDPOINT
```

You should see two hostnames ending in `konghq.com:443`.

## Store the certificate and key in Secrets Manager

The Fargate task reads the certificate and key from Secrets Manager when it starts, so the private key never appears in the task definition, CloudFormation or your shell history:

```bash
export DP_CERT_SECRET_ARN=$(aws secretsmanager create-secret \
  --region $AWS_REGION \
  --name $PROJECT/dp-cluster-cert \
  --description "Kong AI Gateway data plane mTLS certificate and key" \
  --secret-string "$(jq -n --rawfile cert $WORKDIR/dp-cert/tls.crt --rawfile key $WORKDIR/dp-cert/tls.key '{cert: $cert, key: $key}')" \
  --query ARN --output text)
echo $DP_CERT_SECRET_ARN
```

If you re-run this step and the secret already exists, update it instead: `aws secretsmanager put-secret-value --secret-id $PROJECT/dp-cluster-cert --secret-string ...` with the same `jq` expression, then set `DP_CERT_SECRET_ARN` from `aws secretsmanager describe-secret --secret-id $PROJECT/dp-cluster-cert --query ARN --output text`.

## Deploy the data plane on Fargate

```bash
export MY_IP=$(curl -s https://checkip.amazonaws.com)

aws cloudformation deploy \
  --region $AWS_REGION \
  --stack-name $PROJECT-gateway \
  --template-file infra/02-ai-gateway-fargate.yaml \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
      ProjectName=$PROJECT \
      VpcId=$VPC_ID \
      PublicSubnets=$PUBLIC_SUBNETS \
      PrivateSubnets=$PRIVATE_SUBNETS \
      ClusterName=$ECS_CLUSTER \
      CertificateArn=$CERTIFICATE_ARN \
      DomainName=$AWS_DOMAIN \
      HostedZoneId=$HOSTED_ZONE_ID \
      ClusterControlPlane=$KONG_CP_ENDPOINT \
      ClusterTelemetryEndpoint=$KONG_TELEMETRY_ENDPOINT \
      ClusterCertSecretArn=$DP_CERT_SECRET_ARN \
      AllowedIngressCidr=$MY_IP/32
```

It takes about 5 minutes. CloudFormation waits until the ECS service is stable, which needs both tasks to pass the NLB health check. The health check is Kong's `/status/ready` on port 8100, which answers `200` only after the data plane has loaded its configuration from Konnect. So a finished stack already proves the Konnect connection works.

What the task runs, in short:

| Setting | Value | Why |
|---|---|---|
| `KONG_ROLE`, `KONG_DATABASE`, `KONG_KONNECT_MODE` | `data_plane`, `off`, `on` | A database-less data plane managed by Konnect |
| `KONG_CLUSTER_CONTROL_PLANE`, `KONG_CLUSTER_TELEMETRY_ENDPOINT` | the two endpoints above | Where to fetch configuration and send telemetry |
| `KONG_CLUSTER_MTLS` | `pki` | Authenticate with the certificate registered in Konnect |
| `KONG_CLUSTER_CERT`, `KONG_CLUSTER_CERT_KEY` | from Secrets Manager | Injected by ECS at start-up, never stored in the task definition |
| `KONG_STATUS_LISTEN` | `0.0.0.0:8100` | The readiness endpoint the NLB checks |
| Task role | `kong-aigw-kong-task` | The IAM identity Kong signs AWS requests with |

## Check the data plane

In Konnect, open **AI Gateway** → `kong-aws-ai` → **Data Plane Nodes**, or ask kongctl:

```bash
kongctl get ai-gateway nodes --gateway-name kong-aws-ai
```

You should see two nodes, one per Fargate task, with version `2.4.1`.

Follow Kong's logs in CloudWatch:

```bash
aws logs tail /ecs/$PROJECT --region $AWS_REGION --follow --log-stream-name-prefix kong
```

Press `Ctrl+C` to stop following. Look for a line saying the data plane received its configuration, and for no repeated `[error]` lines.

## Test the endpoint

```bash
curl -i https://kong-dp.$AWS_DOMAIN
```

```
HTTP/1.1 404 Not Found
Content-Type: application/json; charset=utf-8
...
{
  "message":"no Route matched with those values",
  ...
}
```

A **404 from Kong is the success signal.** It proves that DNS, the NLB, TLS with your ACM certificate and the Kong data plane on Fargate all work. Kong returns 404 because nothing is published yet. That starts in Step 3.

A new DNS name can take a few minutes to reach your resolver. If curl says `Could not resolve host`, pin the address for now and add the same `--resolve` option to later commands:

```bash
export KONG_IP=$(dig +short kong-dp.$AWS_DOMAIN @8.8.8.8 | head -1)
curl -i --resolve kong-dp.$AWS_DOMAIN:443:$KONG_IP https://kong-dp.$AWS_DOMAIN
```

---

## Verify

- `kongctl get ai-gateway nodes --gateway-name kong-aws-ai` lists two connected nodes.
- `curl -i https://kong-dp.$AWS_DOMAIN` returns **`404`** with Kong's `"no Route matched with those values"` body.

## Common problems

- **The stack waits on `Service` for a long time, then rolls back.** The tasks never became healthy, so the deployment circuit breaker stopped them. Open the stopped tasks' reason: `aws ecs describe-tasks --cluster $ECS_CLUSTER --tasks $(aws ecs list-tasks --cluster $ECS_CLUSTER --desired-status STOPPED --query 'taskArns[0]' --output text) --query 'tasks[0].stoppedReason'`, and read the `kong` log stream. Common causes:
  - `ResourceInitializationError ... secretsmanager`: the secret ARN is wrong, or the task can't reach Secrets Manager. Check the NAT gateway from Step 1.
  - Kong logs a certificate or handshake error with the control plane: `KONG_DP_CERT` wasn't the same certificate as the one in Secrets Manager. Re-run the certificate section, then `kongctl apply` and `put-secret-value`.
  - Kong logs `connection refused` or a DNS error for the cluster endpoint: `KONG_CP_ENDPOINT` or `KONG_TELEMETRY_ENDPOINT` was empty or kept its `https://`.
- **`curl` hangs, then times out.** Your public IP changed since you deployed (for example, you switched networks). Update `AllowedIngressCidr` as shown in [troubleshooting](docs/troubleshooting.md#curl-hangs-and-times-out).
- **`kongctl` says `unauthorized`.** `KONGCTL_DEFAULT_KONNECT_PAT` isn't exported, or the PAT expired.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-2-ai-gateway-on-fargate).

## Tearing this step down

```bash
aws cloudformation delete-stack --region $AWS_REGION --stack-name $PROJECT-gateway
aws cloudformation wait stack-delete-complete --region $AWS_REGION --stack-name $PROJECT-gateway
aws secretsmanager delete-secret --region $AWS_REGION --secret-id $PROJECT/dp-cluster-cert --force-delete-without-recovery
```

Deleting the `kong-aws-ai` AI Gateway in Konnect is covered in [docs/teardown.md](docs/teardown.md).

[← Step 1](1-aws-foundation.md) · **Step 2** · [Step 3 →](3-kong-identity.md)
