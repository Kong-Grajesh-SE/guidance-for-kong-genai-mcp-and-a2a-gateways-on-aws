# Step 1: Build the AWS foundation (network, ECS cluster, domain and TLS)

[← README](README.md) · **Step 1** · [Step 2 →](2-ai-gateway-on-fargate.md)

## Why this step

Kong AI Gateway runs in your own AWS account, so every model, tool and agent call stays on infrastructure you control and IAM governs it. In this guide it runs on **Amazon ECS with AWS Fargate**: no servers or Kubernetes cluster to manage, just containers with an IAM role.

This step builds only AWS resources. Nothing Kong-specific exists yet.

## What it does, in plain English

| You create | What it is for |
|---|---|
| A **VPC** with public and private subnets in two Availability Zones, and one NAT gateway | The load balancer sits in the public subnets. Kong's tasks run in the private subnets with no public IP and reach Konnect and AWS APIs through the NAT gateway. |
| An **ECS cluster** (`kong-aigw`) with Container Insights | Where the Kong AI Gateway data plane runs as a Fargate service in Step 2. |
| A **domain in Route 53** | Gives the gateway a stable public name. Optional if you already have one. |
| A **wildcard ACM certificate** | Lets the load balancer terminate HTTPS with a certificate AWS manages and renews. CloudFormation validates it through Route 53 for you. |

The network, cluster and certificate come from one CloudFormation template, [`infra/01-foundation.yaml`](infra/01-foundation.yaml), so you can read every resource and delete them all in one command.

## Before you start

- AWS CLI v2 configured for an account where you can create VPCs, ECS clusters, IAM roles, CloudFormation stacks, Route 53 records and ACM certificates.
- `jq`, `curl` and `openssl` installed (see the [Prerequisites](README.md#prerequisites) table).
- Optional: `export AWS_PAGER=""`, so AWS CLI output prints straight to the terminal.

> **Keep one terminal.** Every step exports variables that later steps use. If you open a new terminal, re-export them (each step's "Before you start" lists what it needs).

Set the names this guide uses. Keep them, or change them here once:

```bash
export AWS_REGION=us-west-2
export PROJECT=kong-aigw
export WORKDIR=$HOME/kong-aws-guide      # private files (certificate key, client secret) live here, outside the repo
mkdir -p $WORKDIR && chmod 700 $WORKDIR
```

---

## Domain and hosted zone

The gateway is published as `https://kong-dp.<your domain>`. You need a domain with a **public** hosted zone in Route 53.

### Using a domain you already have

Set `AWS_DOMAIN` to it and check that the internet actually reaches that zone, because ACM validation waits forever otherwise:

```bash
export AWS_DOMAIN=<your domain>
export HOSTED_ZONE_ID=$(aws route53 list-hosted-zones \
  --query "HostedZones[?Name=='$AWS_DOMAIN.' && Config.PrivateZone==\`false\`].Id" \
  --output text | cut -d'/' -f3)
echo $HOSTED_ZONE_ID

dig NS $AWS_DOMAIN @8.8.8.8 +short
aws route53 get-hosted-zone --id $HOSTED_ZONE_ID --query "DelegationSet.NameServers" --output text
```

Both commands must list the same name servers. If `dig` returns nothing, or different name servers, the domain isn't delegated to that zone. Fix the delegation at the registrar, or pick another domain.

### Registering a new domain

Route 53 can register a domain and create its hosted zone in one call. The Route 53 Domains API exists only in `us-east-1`. Replace the contact fields with your own.

```bash
export AWS_DOMAIN=kong-aws-ai-guidance.com

aws route53domains register-domain \
  --domain-name $AWS_DOMAIN \
  --duration-in-years 1 \
  --auto-renew \
  --admin-contact 'FirstName=<FIRST NAME>,LastName=<LAST NAME>,ContactType=PERSON,OrganizationName=<ORG NAME>,AddressLine1=<ADDRESS>,City=<CITY>,State=<STATE>,CountryCode=<COUNTRY CODE>,ZipCode=<ZIP CODE>,PhoneNumber=<PHONE NUMBER>,Email=<EMAIL>' \
  --registrant-contact 'FirstName=<FIRST NAME>,LastName=<LAST NAME>,ContactType=PERSON,OrganizationName=<ORG NAME>,AddressLine1=<ADDRESS>,City=<CITY>,State=<STATE>,CountryCode=<COUNTRY CODE>,ZipCode=<ZIP CODE>,PhoneNumber=<PHONE NUMBER>,Email=<EMAIL>' \
  --tech-contact 'FirstName=<FIRST NAME>,LastName=<LAST NAME>,ContactType=PERSON,OrganizationName=<ORG NAME>,AddressLine1=<ADDRESS>,City=<CITY>,State=<STATE>,CountryCode=<COUNTRY CODE>,ZipCode=<ZIP CODE>,PhoneNumber=<PHONE NUMBER>,Email=<EMAIL>' \
  --privacy-protect-admin-contact \
  --privacy-protect-registrant-contact \
  --privacy-protect-tech-contact \
  --region us-east-1
```

Wait until the registration succeeds (this can take from minutes to hours):

```bash
export OPERATION_ID=$(aws route53domains list-operations --region us-east-1 \
  --query "Operations[?DomainName=='$AWS_DOMAIN'] | [0].OperationId" --output text)
aws route53domains get-operation-detail --operation-id $OPERATION_ID \
  --region us-east-1 --query Status --output text
```

When it prints `SUCCESSFUL`, get the hosted zone Route 53 created:

```bash
export HOSTED_ZONE_ID=$(aws route53 list-hosted-zones \
  --query "HostedZones[?Name=='$AWS_DOMAIN.'].Id" --output text | cut -d'/' -f3)
echo $HOSTED_ZONE_ID
```

---

## Deploy the foundation stack

```bash
aws cloudformation deploy \
  --region $AWS_REGION \
  --stack-name $PROJECT-foundation \
  --template-file infra/01-foundation.yaml \
  --parameter-overrides \
      ProjectName=$PROJECT \
      DomainName=$AWS_DOMAIN \
      HostedZoneId=$HOSTED_ZONE_ID
```

Run it from the root of this repo. It takes about 5 minutes, most of it waiting for the NAT gateway and for ACM to issue the certificate. CloudFormation writes the ACM validation record into your hosted zone itself, so there's no CNAME to copy.

Save the outputs. Step 2 uses all of them:

```bash
stack_output() {
  aws cloudformation describe-stacks --region $AWS_REGION --stack-name $1 \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text
}
export VPC_ID=$(stack_output $PROJECT-foundation VpcId)
export PUBLIC_SUBNETS=$(stack_output $PROJECT-foundation PublicSubnets)
export PRIVATE_SUBNETS=$(stack_output $PROJECT-foundation PrivateSubnets)
export ECS_CLUSTER=$(stack_output $PROJECT-foundation ClusterName)
export CERTIFICATE_ARN=$(stack_output $PROJECT-foundation CertificateArn)
env | grep -E '^(VPC_ID|PUBLIC_SUBNETS|PRIVATE_SUBNETS|ECS_CLUSTER|CERTIFICATE_ARN)='
```

All five should have values.

---

## Verify

```bash
aws acm describe-certificate --region $AWS_REGION --certificate-arn $CERTIFICATE_ARN \
  --query Certificate.Status --output text
aws ecs describe-clusters --region $AWS_REGION --clusters $ECS_CLUSTER \
  --query "clusters[0].status" --output text
```

You should see `ISSUED` and `ACTIVE`. That proves the domain is delegated to your hosted zone, ACM trusts it, and the cluster is ready for Kong.

## Common problems

- **The stack sits on `Certificate` for more than 15 minutes, then rolls back.** ACM can't see the validation record. The domain isn't delegated to `HOSTED_ZONE_ID` (re-run the `dig NS` check), the registration hasn't finished, or `HOSTED_ZONE_ID` points at a private zone. Fix it, delete the rolled-back stack (`aws cloudformation delete-stack --stack-name $PROJECT-foundation`) and deploy again.
- **`HOSTED_ZONE_ID` holds two IDs.** You have two public zones with the same name, usually one left over from an earlier setup. Use the one whose name servers match `dig NS`.
- **`aws cloudformation deploy` says the template file doesn't exist.** Run it from the root of this repo.
- **Route 53 Domains commands fail in `us-west-2`.** That API exists only in `us-east-1`, which is why those commands pass `--region us-east-1`.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-1-aws-foundation).

## Tearing this step down

Delete the stack after Step 2's stack is gone (see [docs/teardown.md](docs/teardown.md)):

```bash
aws cloudformation delete-stack --region $AWS_REGION --stack-name $PROJECT-foundation
```

[← README](README.md) · **Step 1** · [Step 2 →](2-ai-gateway-on-fargate.md)
