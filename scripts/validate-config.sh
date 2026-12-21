#!/usr/bin/env bash
# Checks config/kongctl/*.yaml without touching Konnect:
#   1. every resource against the schemas of the installed kongctl (offline);
#   2. every AI Policy's config against that policy's reference schema from
#      Kong's public docs (needs internet; skipped with OFFLINE=1).
# No Konnect access or credentials needed. Run it after upgrading kongctl, and
# before every event.
#
# Needs: kongctl, uv (https://docs.astral.sh/uv/), curl
# Usage: ./scripts/validate-config.sh        OFFLINE=1 ./scripts/validate-config.sh
set -euo pipefail
cd "$(dirname "$0")/.."

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/kongctl" "$WORK/policies"

echo "kongctl $(kongctl version 2>/dev/null | head -1)"
for r in ai_gateway ai_gateway.auth_strategies ai_gateway.consumers ai_gateway.agents \
         ai_gateway.mcp_servers ai_gateway.model_providers ai_gateway.models \
         ai_gateway.policies ai_gateway.data_plane_certificates identity.auth_servers; do
  kongctl explain "$r" --output json > "$WORK/kongctl/$r.json"
done

if [ -z "${OFFLINE:-}" ]; then
  # Reference schema of each policy type used, from the JSON block in Kong's docs page.
  for type in $(awk '/^ai_gateway_policies:/{p=1;next} /^[a-z_]+:/{p=0} p && /^    type:/{print $2}' config/kongctl/*.yaml | sort -u); do
    if curl -sf "https://developer.konghq.com/ai-gateway/policies/${type}/reference.md" -o "$WORK/policies/${type}.md"; then
      python3 -I -c 'import re,sys,json; s=open(sys.argv[1]).read(); m=re.search(r"```json\n(.*?)```", s, re.S); d=json.loads(m.group(1)); json.dump(d["properties"]["config"], open(sys.argv[2],"w"))' \
        "$WORK/policies/${type}.md" "$WORK/policies/${type}.json" || echo "note: could not parse the reference schema for ${type}"
    else
      echo "note: could not download the reference schema for ${type}; its config won't be checked"
    fi
  done
  export POLICY_SCHEMA_DIR="$WORK/policies"
fi

uv run -q --no-project --with pyyaml --with jsonschema \
  python -I scripts/validate_kongctl.py "$WORK/kongctl" config/kongctl/*.yaml
