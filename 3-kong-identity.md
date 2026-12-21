# Step 3: One token issuer for every agent, with Kong Identity

[← Step 2](2-ai-gateway-on-fargate.md) · **Step 3** · [Step 4 →](4-a2a-agentcore.md)

## Why this step

Agents calling models, tools and other agents are machine-to-machine traffic. They need short-lived, scoped tokens that the gateway itself checks, so bad calls stop at the edge and every caller can be identified, limited and reported on.

This guide sets up identity **before** publishing anything. Steps 4 to 6 each attach the same auth strategy to what they publish, so no endpoint is ever reachable without a token, not even for a moment.

**Kong Identity** is the OAuth2 authorization server built into Konnect. You declare it in the same kongctl files as the gateway, so tokens, scopes and gateway policy live in one place. Amazon Cognito, Okta, Entra ID or any OIDC provider would work the same way with the gateway; only the issuer settings change.

## What it does, in plain English

1. **Creates the issuer** ([`config/kongctl/03a-kong-identity.yaml`](config/kongctl/03a-kong-identity.yaml)): an authorization server `kong-aws-authz`, a scope, a `team` claim and a client `demo-agent` that uses the client-credentials grant. Tokens last 15 minutes.
2. **Gets a token** the way an agent would, decodes it, and asks Kong Identity whether it's active (token introspection).
3. **Makes the gateway trust the issuer** ([`config/kongctl/03b-auth-strategy.yaml`](config/kongctl/03b-auth-strategy.yaml)):
   - An `openid-connect` **auth strategy**, `kong-identity-oidc`, in **introspection** mode asks Kong Identity "is this token active?" and caches the answer.
   - An **AI Consumer**, `demo-agent`, is mapped from the token's `client_id`. Konnect analytics and per-consumer limits use it to name the caller.

The introspection setup is the one the EKS version of this guide tested end to end on Kong AI Gateway 2.3.1.

## Before you start

- Steps 1 and 2 are complete, and these are exported:
  - `AWS_REGION`, `PROJECT`, `AWS_DOMAIN`, `HOSTED_ZONE_ID`, `ECS_CLUSTER`, `WORKDIR`
  - `KONG_DP_CERT` (this step re-applies the Step 2 file, which needs it)
  - `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT`
- [jwt-cli](https://github.com/mike-engel/jwt-cli) to decode tokens (optional, but the step shows its output).

---

## Create the issuer

`kongctl` generates the client secret on Konnect and writes it **once** to the folder given by `--secret-output-dir`. It never prints it and never exports it again, so keep that folder private:

```bash
mkdir -p $WORKDIR/identity-secrets && chmod 700 $WORKDIR/identity-secrets
kongctl apply -f config/kongctl/03a-kong-identity.yaml \
  --secret-output-dir $WORKDIR/identity-secrets --auto-approve
```

Read back what Konnect created:

```bash
export ISSUER_URL=$(kongctl get identity auth-server kong-aws-authz --output json --jq '.issuer' -r)
export INTROSPECTION_URL=$ISSUER_URL/introspect
export CLIENT_ID=$(kongctl get identity auth-server client --auth-server-name kong-aws-authz --output json \
  --jq '(if type == "array" then .[] else . end) | select(.name == "demo-agent") | .id' -r)
echo "issuer: $ISSUER_URL"
echo "client: $CLIENT_ID"
```

The issuer looks like `https://xxxxxx.us.identity.konghq.com/auth`.

Load the client secret from the capture folder, without printing it:

```bash
ls -l $WORKDIR/identity-secrets
export CLIENT_SECRET=$(jq -r '.. | .client_secret? // empty' $(find $WORKDIR/identity-secrets -type f) | head -1)
echo "secret length: ${#CLIENT_SECRET}"
```

A length of 0 means the capture file has a different layout from the one the `jq` expression expects. Open the file in `$WORKDIR/identity-secrets` and copy the secret into `CLIENT_SECRET` yourself.

If the folder is empty, the client already existed before this run. Konnect shows a secret only when it creates the client. Delete the `demo-agent` client in Konnect (**Identity** → `kong-aws-authz` → **Clients**) and re-run the `apply`.

Authorization server names are unique per organization and region. If `apply` reports that `kong-aws-authz` is taken, change `name` in the file.

<details>
<summary><b>Fallback: create the client with the Konnect API instead</b> (the tested path from the EKS version)</summary>

If the secret capture doesn't work for you, create the client directly. The create response is the only place the secret appears:

```bash
AUTHZ_SERVER_ID=$(kongctl get identity auth-server kong-aws-authz --output json --jq '.id' -r)
CLIENT_JSON=$(curl -s -X POST "https://us.api.konghq.com/v1/auth-servers/$AUTHZ_SERVER_ID/clients" \
  -H "Authorization: Bearer $PAT" \
  --json '{"name":"demo-agent-api","grant_types":["client_credentials"],"allow_all_scopes":true,"access_token_duration":900,"id_token_duration":900,"response_types":["id_token","token"]}')
export CLIENT_ID=$(echo "$CLIENT_JSON" | jq -r .id)
export CLIENT_SECRET=$(echo "$CLIENT_JSON" | jq -r .client_secret)
echo "client: $CLIENT_ID  secret length: ${#CLIENT_SECRET}"
```

This client isn't in the kongctl file, so delete it in Konnect when you tear down.

</details>

## Get a token, the way an agent does

The [client credentials grant](https://oauth.net/2/grant-types/client-credentials/) exchanges the client ID and secret for an access token:

```bash
export TOKEN=$(curl -s -X POST "$ISSUER_URL/oauth/token" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "grant_type=client_credentials" \
  -d "client_id=$CLIENT_ID" \
  -d "client_secret=$CLIENT_SECRET" \
  -d "scope=ai-gateway" | jq -r '.access_token')
echo $TOKEN | jwt decode - | sed -n '/Token claims/,$p'
```

```
Token claims
------------
{
  "aud": ["kong-aws-ai-gateway"],
  "client_id": "xxxxxxxx",
  "exp": 1771351824,
  "iat": 1771350924,
  "iss": "https://xxxxxxxx.us.identity.konghq.com/auth",
  "scope": "ai-gateway",
  "sub": "xxxxxxxx",
  "team": "demo-team"
}
```

`client_id` identifies the caller, and `exp` is 900 seconds after `iat`. The `team` claim comes from the claim you declared. Policies and analytics can use claims like it.

Now play the gateway's role and ask Kong Identity whether the token is active. This is exactly what the auth strategy does on each request, with the answer cached:

```bash
curl -s -X POST "$INTROSPECTION_URL" -d "token=$TOKEN" -u "$CLIENT_ID:$CLIENT_SECRET" | jq
```

```
{
  "active": true,
  "client_id": "xxxxxxxx",
  "scope": "ai-gateway",
  "team": "demo-team"
}
```

After the token expires, the same call returns `{"active": false}`.

## Make the gateway trust Kong Identity

Set the values [`03b-auth-strategy.yaml`](config/kongctl/03b-auth-strategy.yaml) reads. `cache_tokens_salt` is required by the strategy. Any random value works, but keep the same one on re-runs, so later applies don't change it.

```bash
export KONG_IDENTITY_ISSUER=$ISSUER_URL
export KONG_IDENTITY_INTROSPECTION_URL=$INTROSPECTION_URL
export KONG_IDENTITY_CLIENT_ID=$CLIENT_ID
export KONG_IDENTITY_CLIENT_SECRET=$CLIENT_SECRET
export KONG_OIDC_CACHE_SALT=${KONG_OIDC_CACHE_SALT:-$(openssl rand -hex 16)}
```

The strategy, in short:

```yaml
ai_gateway_auth_strategies:
  - ref: kong-identity-oidc
    type: openid-connect
    config:
      issuer: !env KONG_IDENTITY_ISSUER
      client_id: [!env KONG_IDENTITY_CLIENT_ID]
      client_secret: [!secret {source: !env KONG_IDENTITY_CLIENT_SECRET}]   # write-only in Konnect
      auth_methods: [introspection]
      introspection_endpoint: !env KONG_IDENTITY_INTROSPECTION_URL
      ssl_verify: true
      cache_tokens_salt: !env KONG_OIDC_CACHE_SALT
      consumer_by: [custom_id]
      consumer_claims: [[client_id]]       # map the caller to the demo-agent AI Consumer
      consumer_optional: true              # a valid token still works if no consumer matches
```

Apply it together with the gateway file, because it refers to the `kong-aws-ai` gateway by its `ref`:

```bash
kongctl apply -f config/kongctl/02-ai-gateway.yaml \
              -f config/kongctl/03b-auth-strategy.yaml --auto-approve
```

```bash
kongctl get ai-gateway auth-strategies --gateway-name kong-aws-ai
kongctl get ai-gateway consumers --gateway-name kong-aws-ai
```

You should see the `kong-identity-oidc` strategy and the `demo-agent` consumer. The strategy does nothing until something uses it. Steps 4, 5 and 6 each list it under `access.auth_strategies`.

> **How a rejection works.** When an auth strategy is attached, AI Gateway sends any request with no token, or an invalid or expired one, to a built-in anonymous consumer that answers `401 Unauthorized`. The request never reaches the agent, tool or model. You'll see this in Step 4.

## Save your session

Later steps, [`scripts/verify.sh`](scripts/verify.sh) and the demo all need these values. Save them to a private file so a new terminal can pick up where you left off:

```bash
cat > $WORKDIR/env.sh <<EOF
export AWS_REGION=$AWS_REGION PROJECT=$PROJECT WORKDIR=$WORKDIR AWS_DOMAIN=$AWS_DOMAIN HOSTED_ZONE_ID=$HOSTED_ZONE_ID
export ECS_CLUSTER=$ECS_CLUSTER
export ISSUER_URL=$ISSUER_URL INTROSPECTION_URL=$INTROSPECTION_URL CLIENT_ID=$CLIENT_ID CLIENT_SECRET=$CLIENT_SECRET
export KONG_IDENTITY_ISSUER=$ISSUER_URL KONG_IDENTITY_INTROSPECTION_URL=$INTROSPECTION_URL
export KONG_IDENTITY_CLIENT_ID=$CLIENT_ID KONG_IDENTITY_CLIENT_SECRET=$CLIENT_SECRET KONG_OIDC_CACHE_SALT=$KONG_OIDC_CACHE_SALT
export KONG_DP_CERT="\$(cat $WORKDIR/dp-cert/tls.crt)"
EOF
chmod 600 $WORKDIR/env.sh
```

In a new terminal, run `source $WORKDIR/env.sh` and export `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT` again. The PAT is deliberately not saved.

---

## Verify

- `kongctl get identity auth-server kong-aws-authz` shows the authorization server.
- A token from `$ISSUER_URL/oauth/token` decodes with your `client_id`, and introspection says `"active": true`.
- `kongctl get ai-gateway auth-strategies --gateway-name kong-aws-ai` lists `kong-identity-oidc`.

## Common problems

- **`CLIENT_SECRET` is empty.** See [Create the issuer](#create-the-issuer): read it from the capture file, or use the API fallback.
- **The token request returns `invalid_client`.** The ID and secret don't match, usually because the secret came from an earlier client. Recreate the client and capture the new secret.
- **Introspection returns `401`.** Introspection authenticates with the client ID and secret, so the same mismatch applies.
- **`kongctl apply` says `kong-aws-ai` can't be resolved.** You applied `03b-auth-strategy.yaml` on its own. Pass `02-ai-gateway.yaml` too, as shown.
- **`kongctl` asks for a secret selection, or refuses `client_secret`.** The field is write-only, so it must use `!secret`, as the file does. Re-run the apply with `KONG_IDENTITY_CLIENT_SECRET` exported.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-3-kong-identity).

## Tearing this step down

[docs/teardown.md](docs/teardown.md) deletes the auth strategy, the consumer and the authorization server with `kongctl delete`. Delete `$WORKDIR/identity-secrets` and `$WORKDIR/env.sh` when you're done with the guide.

[← Step 2](2-ai-gateway-on-fargate.md) · **Step 3** · [Step 4 →](4-a2a-agentcore.md)
