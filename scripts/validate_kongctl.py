"""Validate kongctl declarative files against their schemas.

Called by scripts/validate-config.sh.

1. Every resource is checked against the JSON Schema of the installed kongctl
   (kongctl explain --output json), offline.
2. Every AI Policy's `config` (a free-form map in kongctl's schema) is checked
   against the policy's reference schema from Kong's docs, if
   POLICY_SCHEMA_DIR holds <policy type>.json files: unknown keys, bad enum
   values and missing required fields.

YAML tags (!env, !ref, !secret, !file, !lookup) are replaced with placeholder
strings, since kongctl resolves them at plan time.

Usage: python validate_kongctl.py <schema_dir> <file>...
"""
import json
import os
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator


class Loader(yaml.SafeLoader):
    pass


for t in ("!env", "!ref", "!secret", "!file", "!lookup"):
    Loader.add_constructor(t, lambda l, n, t=t: f"<{t}>")

ROOTS = {
    "ai_gateways": "ai_gateway",
    "ai_gateway_auth_strategies": "ai_gateway.auth_strategies",
    "ai_gateway_consumers": "ai_gateway.consumers",
    "ai_gateway_agents": "ai_gateway.agents",
    "ai_gateway_mcp_servers": "ai_gateway.mcp_servers",
    "ai_gateway_model_providers": "ai_gateway.model_providers",
    "ai_gateway_models": "ai_gateway.models",
    "ai_gateway_policies": "ai_gateway.policies",
    "ai_gateway_data_plane_certificates": "ai_gateway.data_plane_certificates",
}


def check_policy_config(cfg, schema, path, problems):
    """Recursive key / enum / required check of a policy config against its reference schema."""
    props = schema.get("properties", {})
    for req in schema.get("required", []):
        if req not in cfg:
            problems.append(f"{path}: missing required '{req}'")
    for key, val in cfg.items():
        if key not in props:
            problems.append(f"{path}.{key}: not in the policy's schema")
            continue
        sub = props[key]
        placeholder = isinstance(val, str) and val.startswith("<!")
        if "enum" in sub and not placeholder and val not in sub["enum"]:
            problems.append(f"{path}.{key}: {val!r} not one of {sub['enum']}")
        if isinstance(val, dict) and "properties" in sub:
            check_policy_config(val, sub, f"{path}.{key}", problems)
        if isinstance(val, list) and isinstance(sub.get("items"), dict) and "properties" in sub["items"]:
            for i, item in enumerate(val):
                if isinstance(item, dict):
                    check_policy_config(item, sub["items"], f"{path}.{key}[{i}]", problems)


schema_dir = Path(sys.argv[1])
policy_dir = Path(os.environ["POLICY_SCHEMA_DIR"]) if os.environ.get("POLICY_SCHEMA_DIR") else None
errors = 0
for f in sys.argv[2:]:
    doc = yaml.load(open(f), Loader=Loader)
    items = []
    for key, val in doc.items():
        if key == "_defaults":
            continue
        if key == "identity":
            for r in val.get("auth_servers", []):
                items.append(("identity.auth_servers", r))
            continue
        if key not in ROOTS:
            print(f"{f}: unknown root key {key}")
            errors += 1
            continue
        for r in val:
            items.append((ROOTS[key], r))
    for path, res in items:
        schema = json.load(open(schema_dir / f"{path}.json"))
        errs = sorted(Draft202012Validator(schema).iter_errors(res), key=lambda e: list(e.path))
        name = res.get("ref")
        if not errs:
            print(f"OK    {f}  {path}  {name}")
        for e in errs:
            errors += 1
            loc = "/".join(str(p) for p in e.absolute_path)
            print(f"ERROR {f}  {path}  {name}  at {loc or '<root>'}: {e.message[:300]}")
        if path == "ai_gateway.policies" and policy_dir:
            ref_file = policy_dir / f"{res['type']}.json"
            if not ref_file.exists():
                print(f"SKIP  {f}  policy {name}: no reference schema for type {res['type']}")
                continue
            problems = []
            check_policy_config(res.get("config", {}), json.load(open(ref_file)), "config", problems)
            if not problems:
                print(f"OK    {f}  policy config  {name} ({res['type']})")
            for p in problems:
                errors += 1
                print(f"ERROR {f}  policy config  {name} ({res['type']})  {p}")
sys.exit(1 if errors else 0)
