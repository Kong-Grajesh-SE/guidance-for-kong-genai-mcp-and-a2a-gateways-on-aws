# Step 3: One token issuer for every agent, with Kong Identity

[← Step 2](2-ai-gateway-on-fargate.md) · **Step 3** · [Step 4 →](4-a2a-agentcore.md)

## Why this step

Agents calling models, tools and other agents are machine-to-machine traffic. They need short-lived, scoped tokens that the gateway itself checks, so bad calls stop at the edge and every caller can be identified, limited and reported on.

This guide sets up identity **before** publishing anything. Steps 4 to 6 each attach the same auth strategy to what they publish, so no endpoint is ever reachable without a token, not even for a moment.

**Kong Identity** is the OAuth2 authorization server built into Konnect. You declare it in the same kongctl files as the gateway, so tokens, scopes and gateway policy live in one place. Amazon Cognito, Okta, Entra ID or any OIDC provider would work the same way with the gateway; only the `issuer` changes.

## What it does, in plain English

1. **Creates the issuer** ([`config/kongctl/03a-kong-identity.yaml`](config/kongctl/03a-kong-identity.yaml)): an authorization server `kong-aws-authz`, a scope, a `team` claim and a client `demo-agent` that uses the client-credentials grant. Tokens last 15 minutes.
2. **Gets a token** the way an agent would, and decodes it.
3. **Makes the gateway trust the issuer** ([`config/kongctl/03b-auth-strategy.yaml`](config/kongctl/03b-auth-strategy.yaml)):
   - An `openid-connect` **auth strategy** checks each token's signature, expiry, issuer and audience against Kong Identity's published keys. Kong doesn't call Kong Identity per request.
   - An **AI Consumer**, `demo-agent`, is mapped from the token's `client_id` claim. Konnect analytics and per-consumer limits use it to name the caller.

## Before you start

- Steps 1 and 2 are complete and `AWS_REGION`, `PROJECT`, `AWS_DOMAIN`, `HOSTED_ZONE_ID`, `ECS_CLUSTER`, `WORKDIR`, `KONG_DP_CERT`, `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT` are exported. `KONG_DP_CERT` is needed because this step re-applies the Step 2 file.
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

A length of 0 means the capture file has a different layout from the one the `jq` expression expects. Open the file in `$WORKDIR/identity-secrets` and copy the secret into `CLIENT_SECRET` yourself. If the capture folder is empty, the client already existed before this run. Konnect shows a secret only when it creates the client, so delete the `demo-agent` client in Konnect (**Identity** → `kong-aws-authz` → **Clients**) and re-run the `apply`.

Authorization server names are unique per organization and region. If `apply` reports that `kong-aws-authz` is taken, change `name` in the file.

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

Four claims matter to the gateway:

- `iss`: the issuer the auth strategy trusts.
- `aud`: must be `kong-aws-ai-gateway`.
- `client_id`: maps the token to the `demo-agent` AI Consumer.
- `exp`: 900 seconds after `iat`.

The `team` claim comes from the claim you declared. Policies and analytics can use claims like it.

The discovery document lists the issuer and the key set Kong uses to check signatures:

```bash
curl -s $ISSUER_URL/.well-known/openid-configuration | jq '{issuer, token_endpoint, jwks_uri}'
```

## Make the gateway trust Kong Identity

Set the three values [`03b-auth-strategy.yaml`](config/kongctl/03b-auth-strategy.yaml) reads. `cache_tokens_salt` is required by the strategy; any random value works, but keep the same one on re-runs so the plan stays clean.

```bash
export KONG_IDENTITY_ISSUER=$ISSUER_URL
export KONG_IDENTITY_CLIENT_ID=$CLIENT_ID
export KONG_OIDC_CACHE_SALT=${KONG_OIDC_CACHE_SALT:-$(openssl rand -hex 16)}
```

Apply it together with the gateway file, because it refers to the `kong-aws` gateway by its `ref`:

```bash
kongctl apply -f config/kongctl/02-ai-gateway.yaml \
              -f config/kongctl/03b-auth-strategy.yaml --auto-approve
```

```bash
kongctl get ai-gateway auth-strategies --gateway-name kong-aws
kongctl get ai-gateway consumers --gateway-name kong-aws
```

You should see the `kong-identity` strategy and the `demo-agent` consumer. The strategy does nothing until something uses it. Steps 4, 5 and 6 each list it under `access.auth_strategies`.

> **How a rejection works.** When an auth strategy is attached, AI Gateway sends any request with no token, an invalid token or a token that maps to no known consumer to a built-in anonymous consumer that answers `401 Unauthorized`. The request never reaches the agent, tool or model. You'll see this in Step 4.

## Save your session

Later steps, [`scripts/verify.sh`](scripts/verify.sh) and the demo all need these values. Save them to a private file so a new terminal can pick up where you left off:

```bash
cat > $WORKDIR/env.sh <<EOF
export AWS_REGION=$AWS_REGION PROJECT=$PROJECT WORKDIR=$WORKDIR AWS_DOMAIN=$AWS_DOMAIN HOSTED_ZONE_ID=$HOSTED_ZONE_ID
export ECS_CLUSTER=$ECS_CLUSTER
export ISSUER_URL=$ISSUER_URL CLIENT_ID=$CLIENT_ID CLIENT_SECRET=$CLIENT_SECRET
export KONG_IDENTITY_ISSUER=$ISSUER_URL KONG_IDENTITY_CLIENT_ID=$CLIENT_ID KONG_OIDC_CACHE_SALT=$KONG_OIDC_CACHE_SALT
export KONG_DP_CERT="\$(cat $WORKDIR/dp-cert/tls.crt)"
EOF
chmod 600 $WORKDIR/env.sh
```

In a new terminal, run `source $WORKDIR/env.sh` and export `PAT` and `KONGCTL_DEFAULT_KONNECT_PAT` again. The PAT is deliberately not saved.

---

## Verify

- `kongctl get identity auth-server kong-aws-authz` shows the authorization server.
- A token from `$ISSUER_URL/oauth/token` decodes with `aud` `kong-aws-ai-gateway` and your `client_id`.
- `kongctl get ai-gateway auth-strategies --gateway-name kong-aws` lists `kong-identity`.

## Common problems

- **`CLIENT_SECRET` is empty.** See [Create the issuer](#create-the-issuer): read it from the capture file, or recreate the client.
- **The token request returns `invalid_client`.** The ID and secret don't match, usually because the secret came from an earlier client. Recreate the client and capture the new secret.
- **The token has no `aud`, or a different one.** The auth server's `audience` was changed. The auth strategy's `audience_required` must equal it.
- **`kongctl apply` says `kong-aws` can't be resolved.** You applied `03b-auth-strategy.yaml` on its own. Pass `02-ai-gateway.yaml` too, as shown.
- **More:** see [docs/troubleshooting.md](docs/troubleshooting.md#step-3-kong-identity).

## Tearing this step down

[docs/teardown.md](docs/teardown.md) deletes the auth strategy, the consumer and the authorization server with `kongctl delete`. Delete `$WORKDIR/identity-secrets` and `$WORKDIR/env.sh` when you're done with the guide.

[← Step 2](2-ai-gateway-on-fargate.md) · **Step 3** · [Step 4 →](4-a2a-agentcore.md)
