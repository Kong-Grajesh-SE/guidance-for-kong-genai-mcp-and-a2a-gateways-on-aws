# Tear everything down

Back to the [README](../README.md).

This page removes everything the guide creates, in a safe order: the Bedrock guardrail, the AgentCore runtime, the Konnect configuration, the Fargate stack, then the foundation stack. Run it from the root of this repo, section by section, and check each result before moving on.

The ongoing costs are the NAT gateway, the NLB, the Fargate tasks and the AgentCore runtime, plus Bedrock tokens while the Step 7 agent runs. Removing the two CloudFormation stacks stops most of them.

## 0. Restore your session

```bash
source $HOME/kong-aws-guide/env.sh
export PAT=<YOUR_PAT>
export KONGCTL_DEFAULT_KONNECT_PAT=$PAT
export AWS_PAGER=""
```

kongctl resolves `!env` values even when deleting, so the variables from every step must be set. `env.sh` holds them.

## 1. Bedrock Guardrail (Step 6)

```bash
aws bedrock delete-guardrail --region $AWS_REGION --guardrail-identifier $GUARDRAIL_ID
```

## 2. AgentCore runtime (Step 4)

From the `agentcorekong` project folder:

```bash
cd $WORKDIR/agentcorekong
agentcore remove all -y
agentcore deploy --region us-west-2
cd -
```

`remove all` empties the project and `deploy` applies the removal, deleting the runtime. Its log group stays. Delete it if you don't need the logs:

```bash
aws logs delete-log-group --region $AWS_REGION --log-group-name /aws/bedrock-agentcore/runtimes/$AGENTCORE_ID-DEFAULT
```

The CDK bootstrap stack (`CDKToolkit`) stays in the account. Delete it only if nothing else uses CDK there.

If you did Step 7, remove the agent's secret and its IAM policy now that no runtime uses them. Detach the policy from any role first, so the delete doesn't fail with `DeleteConflict`; the runtime's removal normally detaches it already:

```bash
for role in $(aws iam list-entities-for-policy --policy-arn $AGENT_SECRET_POLICY_ARN --query 'PolicyRoles[].RoleName' --output text); do
  aws iam detach-role-policy --role-name $role --policy-arn $AGENT_SECRET_POLICY_ARN
done
aws iam delete-policy --policy-arn $AGENT_SECRET_POLICY_ARN
aws secretsmanager delete-secret --region $AWS_REGION --secret-id $PROJECT/inventory-agent --force-delete-without-recovery
```

## 3. Konnect: models, MCP server, agent, identity, AI Gateway (Steps 2 to 6)

Preview, then delete everything the kongctl files declare:

```bash
FILES=(-f config/kongctl/02-ai-gateway.yaml -f config/kongctl/03a-kong-identity.yaml
       -f config/kongctl/03b-auth-strategy.yaml -f config/kongctl/04-a2a-agent.yaml
       -f config/kongctl/05-mcp-server.yaml -f config/kongctl/06-llm-bedrock.yaml
       -f config/kongctl/08-rate-limit.yaml -f config/kongctl/09-observability.yaml)
kongctl delete "${FILES[@]}" --dry-run
kongctl delete "${FILES[@]}" --auto-approve
```

The dry run lists the AI Gateway and everything under it, the Kong Identity authorization server, its scope, claim and client. Deletion is limited to the `kong-aws-guidance` namespace, so nothing else in your organization is touched.

Check:

```bash
kongctl get ai-gateways
kongctl get identity auth-servers
```

Neither should list `kong-aws-ai` or `kong-aws-authz`.

## 4. Kong AI Gateway on Fargate (Step 2)

```bash
aws cloudformation delete-stack --region $AWS_REGION --stack-name $PROJECT-gateway
aws cloudformation wait stack-delete-complete --region $AWS_REGION --stack-name $PROJECT-gateway

aws secretsmanager delete-secret --region $AWS_REGION \
  --secret-id $PROJECT/dp-cluster-cert --force-delete-without-recovery
```

This removes the ECS service and tasks, the NLB, the target group, the security groups, both IAM roles, the log group and the `kong-dp.<your domain>` record. If you did Step 9, it also removes the ADOT sidecar's IAM policy, the metrics log group and the CloudWatch dashboard. Metrics already in CloudWatch expire on their own, and X-Ray keeps traces for 30 days.

## 5. Foundation (Step 1)

```bash
aws cloudformation delete-stack --region $AWS_REGION --stack-name $PROJECT-foundation
aws cloudformation wait stack-delete-complete --region $AWS_REGION --stack-name $PROJECT-foundation
```

This removes the ECS cluster, the NAT gateway and its Elastic IP, the VPC and the ACM certificate. CloudFormation also removes the ACM validation record it wrote into your hosted zone.

If the delete fails on the VPC, something outside the guide still uses it (for example a leftover network interface). The stack's **Events** tab names the resource.

## 6. Domain and hosted zone (Step 1, only if you registered a domain for this guide)

A hosted zone costs a monthly fee while it exists, and the registration was set to auto-renew.

```bash
aws route53domains disable-domain-auto-renew --region us-east-1 --domain-name $AWS_DOMAIN
```

To delete the hosted zone, first remove every record except the `NS` and `SOA` records, then run `aws route53 delete-hosted-zone --id $HOSTED_ZONE_ID`. Deleting the zone of a domain you keep breaks its DNS. Skip this if you use the domain for anything else.

## 7. Local files

```bash
rm -rf $HOME/kong-aws-guide      # certificate key, client secret, env.sh, AgentCore project
```

Revoke the Konnect Personal Access Token in Konnect if you created it only for this guide.

## Check the bill

Check the Billing console a day later to confirm nothing is still running: look for ECS, Elastic Load Balancing, NAT gateway (VPC), Bedrock and Bedrock AgentCore charges.
