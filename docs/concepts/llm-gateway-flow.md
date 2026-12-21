> **Concept doc. No commands.** What happens to a model call inside Kong's LLM Gateway. The commands are in [Step 6](../../6-llm-gateway-bedrock.md). Back to the [README](../../README.md#architecture).

# The LLM Gateway flow

![LLM flow: an app calls Kong's OpenAI-compatible endpoint with a Kong Identity token; Kong runs the Bedrock Guardrail and the token limit, then calls the Bedrock Converse API with its ECS task role](../../images/step6-llm/01-llm-flow.svg)
*Step 6's LLM path.*

## One call, step by step

1. **The app calls one endpoint in one format.** `POST https://kong-dp.<domain>/llm/v1/chat/completions`, OpenAI Chat Completions format, `"model": "bedrock-chat"`, and a Kong Identity bearer token. Any OpenAI-compatible SDK works by changing `base_url`.
2. **Kong identifies the caller.** The `kong-identity` auth strategy validates the token and maps it to the `demo-agent` consumer. No valid token means `401`, and nothing else runs.
3. **The model's policies run on the request.** Either can stop the call before the model sees it:
   - `ai-aws-guardrails` sends the prompt to Bedrock's `ApplyGuardrail` API, signed with the task role. If the guardrail intervenes, Kong rejects the request.
   - `ai-rate-limiting-advanced` checks the token budget for the current window. Over the limit means `429`.
4. **Kong translates and signs.** The AI Model maps `bedrock-chat` to its target, the Bedrock model or inference profile in `BEDROCK_MODEL_ID`. It converts the OpenAI request to the Bedrock **Converse** API and signs it with SigV4 using the ECS task role.
5. **The guardrail checks the answer** (`guarding_mode: BOTH`), masking or blocking as the guardrail says.
6. **Kong records usage and returns an OpenAI-shaped response.** Input and output tokens and the estimated cost go to Konnect analytics under the consumer, and count toward the token limit.

## Why put this in a gateway

| Without a gateway | With Kong's LLM Gateway |
|---|---|
| Every app gets IAM permissions for Bedrock, or a Bedrock API key | Only the gateway's task role can invoke models |
| Every app calls `ApplyGuardrail` itself, or doesn't | The guardrail runs on every call, for every app |
| Rate limits per app, in requests | Limits in tokens (or cost) per model, consumer or group |
| Switching models means changing every app | Change the AI Model's target, apply, done |
| A second provider means a second SDK in every app | Add a provider as another target, with weighted, latency-based or semantic balancing |
| Spend shows up in Cost Explorer afterwards | Tokens and cost per consumer in Konnect as it happens |

## AWS pieces it relies on

- **Amazon Bedrock**: the models, through the Converse and ConverseStream APIs.
- **Amazon Bedrock Guardrails**: your guardrail definition stays in Bedrock; Kong calls it.
- **IAM**: the task role's `bedrock:InvokeModel*` and `bedrock:ApplyGuardrail` permissions are the only model access in the system.
- **Optional:**
  - A Bedrock runtime **VPC endpoint** (`vpc_endpoint` on the target), so model traffic stays on PrivateLink.
  - **ElastiCache or MemoryDB**, for shared rate-limit counters and semantic caching.
