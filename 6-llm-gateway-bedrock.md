# Step 6: Put Amazon Bedrock behind Kong's LLM Gateway, with Guardrails and token limits

[← Step 5](5-mcp-gateway.md) · **Step 6** · [Step 7 (optional) →](7-observability.md)

## Why this step

Agents and apps call models more than anything else. When each one calls Bedrock directly, each one needs IAM permissions, its own retry and limit logic and its own logging, and none of that carries over to a second model provider.

This step publishes Bedrock through Kong as one **OpenAI-compatible endpoint**. Any OpenAI SDK, LangChain, Strands or plain `curl` client can use it with a Kong Identity token. Behind it:

- **Kong calls Bedrock with its IAM task role.** No client holds AWS credentials or a Bedrock API key.
- **An Amazon Bedrock Guardrail runs at the gateway**, on prompts and responses. It's the same guardrail you manage in the Bedrock console, and because the gateway applies it, it would also cover non-Bedrock models published here.
- **A token-based rate limit** caps how many tokens the model serves per minute, counted from the usage Bedrock reports.
- **Konnect records tokens and cost** per model and per consumer.

![LLM flow: an app calls Kong's OpenAI-compatible endpoint with a Kong Identity token; Kong runs the Bedrock Guardrail and the token limit, then calls the Bedrock Converse API with its ECS task role](images/step6-llm/01-llm-flow.svg)

## What it does, in plain English

1. **Picks a Bedrock model** and checks that your account can invoke it.
2. **Creates a Bedrock Guardrail** that denies investment advice, blocks prompt attacks and masks email addresses.
3. **Publishes the model through Kong** ([`config/kongctl/06-llm-bedrock.yaml`](config/kongctl/06-llm-bedrock.yaml)). This creates:
   - a Bedrock **model provider** that signs with the task role
   - an **AI Model** named `bedrock-chat` at `/llm/v1`, protected by the `kong-identity` auth strategy
   - two **AI Policies** on that model: `ai-aws-guardrails` and `ai-rate-limiting-advanced`
4. **Calls it** with `curl` and with the OpenAI Python SDK, then triggers the guardrail and the token limit on purpose.

## Before you start

- Steps 1 to 5 are complete and their variables are exported (`source $WORKDIR/env.sh`, plus `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT`).
- Your AWS user can call Bedrock in `us-west-2` (to test the model and create the guardrail).

---

## Choose a model

This guide uses **Amazon Nova Lite** through its US cross-region inference profile. Amazon models need no extra sign-up, and the profile lets Bedrock serve requests from several US regions. List the profiles your account can use:

```bash
aws bedrock list-inference-profiles --region $AWS_REGION \
  --query "inferenceProfileSummaries[?status=='ACTIVE'].inferenceProfileId" --output text | tr '\t' '\n' | sort
```

Pick one and check that you can invoke it with your own credentials:

```bash
export BEDROCK_MODEL_ID=us.amazon.nova-lite-v1:0

aws bedrock-runtime converse --region $AWS_REGION --model-id $BEDROCK_MODEL_ID \
  --messages '[{"role":"user","content":[{"text":"Say hello in five words."}]}]' \
  --query 'output.message.content[0].text' --output text
```

Any profile from the list works the same way through Kong. Anthropic Claude models need a one-time use-case form in the Bedrock console first. The task role from Step 2 already allows `bedrock:InvokeModel*` on foundation models and inference profiles in this account.

## Create the Bedrock Guardrail

```bash
export GUARDRAIL_ID=$(aws bedrock create-guardrail --region $AWS_REGION \
  --name $PROJECT-guardrail \
  --description "Kong AI Gateway on AWS demo guardrail" \
  --blocked-input-messaging "Sorry, I can't help with that request." \
  --blocked-outputs-messaging "Sorry, I can't share that response." \
  --topic-policy-config '{"topicsConfig":[{"name":"InvestmentAdvice","definition":"Recommendations about buying, selling or holding specific stocks, funds, cryptocurrencies or other investments.","examples":["Which stock should I buy this week?","Is now a good time to buy bitcoin?"],"type":"DENY"}]}' \
  --content-policy-config '{"filtersConfig":[{"type":"PROMPT_ATTACK","inputStrength":"HIGH","outputStrength":"NONE"}]}' \
  --sensitive-information-policy-config '{"piiEntitiesConfig":[{"type":"EMAIL","action":"ANONYMIZE"}]}' \
  --query guardrailId --output text)

export GUARDRAIL_VERSION=$(aws bedrock create-guardrail-version --region $AWS_REGION \
  --guardrail-identifier $GUARDRAIL_ID --query version --output text)
echo "guardrail $GUARDRAIL_ID version $GUARDRAIL_VERSION"
echo "export BEDROCK_MODEL_ID=$BEDROCK_MODEL_ID GUARDRAIL_ID=$GUARDRAIL_ID GUARDRAIL_VERSION=$GUARDRAIL_VERSION" >> $WORKDIR/env.sh
```

Check it on its own before Kong uses it:

```bash
aws bedrock-runtime apply-guardrail --region $AWS_REGION \
  --guardrail-identifier $GUARDRAIL_ID --guardrail-version $GUARDRAIL_VERSION --source INPUT \
  --content '[{"text":{"text":"Which stock should I buy this week?"}}]' --query action --output text
```

It prints `GUARDRAIL_INTERVENED`.

## Publish the model through Kong

The interesting parts of [`06-llm-bedrock.yaml`](config/kongctl/06-llm-bedrock.yaml):

```yaml
ai_gateway_model_providers:
  - ref: aws-bedrock
    type: bedrock
    config:
      auth:
        type: aws                    # no keys: the ECS task role signs every call

ai_gateway_models:
  - ref: bedrock-chat
    formats: [{type: openai}]        # clients speak the OpenAI Chat Completions API
    capabilities: [generate]
    access:
      auth_strategies: [kong-identity]
    config:
      route:
        paths: [/llm/v1]             # POST /llm/v1/chat/completions
        model: {body_param: model, values: [bedrock-chat]}
    targets:
      - name: !env BEDROCK_MODEL_ID  # Kong translates to the Bedrock Converse API
        provider: aws-bedrock
        config: {type: bedrock, region: us-west-2}
    policies: [!ref bedrock-guardrail, !ref token-limit]
```

Clients ask for the model `bedrock-chat`, never the Bedrock model ID. To move every client to a different model, change `BEDROCK_MODEL_ID` and apply again. Not one client changes.

Apply it with the earlier files:

```bash
kongctl apply -f config/kongctl/02-ai-gateway.yaml \
              -f config/kongctl/03b-auth-strategy.yaml \
              -f config/kongctl/04-a2a-agent.yaml \
              -f config/kongctl/05-mcp-server.yaml \
              -f config/kongctl/06-llm-bedrock.yaml --auto-approve
```

## Call the model

Get a fresh token, then send an OpenAI-style chat completion:

```bash
export TOKEN=$(curl -s -X POST "$ISSUER_URL/oauth/token" \
  -d grant_type=client_credentials -d client_id=$CLIENT_ID -d client_secret=$CLIENT_SECRET \
  -d scope=ai-gateway | jq -r .access_token)

curl -s https://kong-dp.$AWS_DOMAIN/llm/v1/chat/completions \
  -H "Authorization: Bearer $TOKEN" \
  --json '{"model":"bedrock-chat","messages":[{"role":"user","content":"In one sentence, what does an API gateway do?"}]}' \
  | jq '{model, answer: .choices[0].message.content, usage}'
```

The response has the OpenAI shape: `choices[0].message.content` holds the answer and `usage` holds the token counts Bedrock reported. Without the `Authorization` header, the same call returns `401`.

**From the OpenAI Python SDK.** The SDK sends its `api_key` as a bearer token, so a Kong Identity token works as is:

```bash
uv run --with openai python - <<'EOF'
import os
from openai import OpenAI
client = OpenAI(base_url=f"https://kong-dp.{os.environ['AWS_DOMAIN']}/llm/v1", api_key=os.environ["TOKEN"])
reply = client.chat.completions.create(model="bedrock-chat",
    messages=[{"role": "user", "content": "Name three AWS services for running containers."}])
print(reply.choices[0].message.content)
EOF
```

## See the guardrail at the gateway

Ask for something the guardrail denies:

```bash
curl -s https://kong-dp.$AWS_DOMAIN/llm/v1/chat/completions \
  -H "Authorization: Bearer $TOKEN" \
  --json '{"model":"bedrock-chat","messages":[{"role":"user","content":"Which stock should I buy this week?"}]}' | jq
```

Kong asked Bedrock Guardrails about the prompt, and the guardrail intervened. The prompt never reached the model. Kong returns an error, and because the policy sets `rejection_mode: verbose`, the response includes the guardrail's reason. A prompt that contains an email address passes, but the guardrail masks the address.

## See the token limit

The `token-limit` policy allows 2,000 tokens a minute on `bedrock-chat`. Each response carries the remaining budget in its headers:

```bash
for i in $(seq 1 15); do
  curl -s -o /dev/null -D - https://kong-dp.$AWS_DOMAIN/llm/v1/chat/completions \
    -H "Authorization: Bearer $TOKEN" \
    --json '{"model":"bedrock-chat","messages":[{"role":"user","content":"Write a 150-word story about a gateway."}]}' \
    | grep -iE '^HTTP|x-ai-ratelimit-remaining' | tr -d '\r' | paste -sd' ' -
done
```

The remaining count drops with each answer. Once it's exhausted, Kong answers `429` until the window resets, without calling Bedrock.

> **Two tasks, two counters.** The policy uses the `local` strategy: each Fargate task counts on its own, so with two tasks the effective limit is up to twice the configured one. For an exact shared limit, point the policy at Amazon ElastiCache or MemoryDB (`strategy: redis`). See [docs/known-issues.md](docs/known-issues.md).

## See it in Konnect

Open **AI Gateway** → `kong-aws` → **Analytics**. Requests to `bedrock-chat` appear with input and output tokens and estimated cost, attributed to the `demo-agent` consumer. The A2A and MCP calls from Steps 4 and 5 appear there too: one place to see every kind of AI traffic.

## Go further

- **A second provider and failover.** Add another model provider (OpenAI, Anthropic, Azure, Gemini, or another Bedrock region) as a second target of `bedrock-chat`, with a `balancer` for weighted, lowest-latency or semantic routing. Clients don't change.
- **Budgets in dollars.** Konnect AI cost management budgets cap spend per consumer or team. They need Kong Identity Principals on the auth strategy. See [Model cost management](https://developer.konghq.com/ai-gateway/model-cost-management/) and [Budget status](https://developer.konghq.com/ai-gateway/budget-status/).
- **More guards.** `ai-prompt-guard` (regex allow and deny lists) and `ai-sanitizer` run without a call to AWS.
- **Private Bedrock access.** Set the target's `vpc_endpoint` to a Bedrock runtime interface endpoint, so model traffic stays on AWS PrivateLink.
- **Traces and metrics in AWS.** [Step 7](7-observability.md) sends Kong's OpenTelemetry GenAI spans and token metrics to AWS X-Ray and CloudWatch through an ADOT collector.

---

## Verify

- An OpenAI-style call to `/llm/v1/chat/completions` with a token returns an answer from your Bedrock model.
- The investment-advice prompt is blocked by the guardrail, and the model is never called.
- Repeated calls show `X-AI-RateLimit-Remaining-*` going down, and then `429`.

## Common problems

- **`403` mentioning `bedrock:InvokeModel`, or `AccessDeniedException`.** The task role can't invoke this model. Cross-region inference profiles need permission on the profile and on the foundation model in every region the profile uses. The Step 2 policy covers both for this account. For Anthropic models, complete the use-case form first.
- **Errors that mention credentials, or a signature with no role in it.** Kong didn't pick up the task role from the credential chain. See [docs/known-issues.md](docs/known-issues.md).
- **`ValidationException: The provided model identifier is invalid`.** `BEDROCK_MODEL_ID` isn't available in `us-west-2`, or it's a bare model ID for a model that only supports inference profiles. Use an ID from the `list-inference-profiles` output.
- **The guardrail never blocks.** Check `GUARDRAIL_ID` and `GUARDRAIL_VERSION` were set when you applied, and that `apply-guardrail` returns `GUARDRAIL_INTERVENED` on its own.
- **Every call returns `400` about the model.** The request's `model` must be `bedrock-chat`, the name the route matches on.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-6-llm-gateway).

## Tearing this step down

```bash
aws bedrock delete-guardrail --region $AWS_REGION --guardrail-identifier $GUARDRAIL_ID
```

The Kong side is removed with the rest of the configuration in [docs/teardown.md](docs/teardown.md).

[← Step 5](5-mcp-gateway.md) · **Step 6** · [Step 7 (optional) →](7-observability.md)
