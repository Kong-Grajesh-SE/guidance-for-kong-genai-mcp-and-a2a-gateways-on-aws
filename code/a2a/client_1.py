"""A second agent that talks to the AgentCore agent through Kong AI Gateway.

It does what any A2A client agent does:
  1. gets a short-lived token from Kong Identity (OAuth2 client credentials),
  2. discovers the remote agent's Agent Card through Kong,
  3. sends A2A JSON-RPC messages (message/send) to the URL the card advertises.
     message/send is the A2A 0.3 method: the Step 4 stub accepts it (it keeps 0.3
     compatibility), and so does the Step 7 Strands agent (A2A SDK 0.3).

The caller never holds AWS credentials: Kong checks the token and signs the
call to Bedrock AgentCore with its own IAM role.

Environment (from Steps 1-3 of the guide):
  AWS_DOMAIN     the gateway is https://kong-dp.$AWS_DOMAIN
  ISSUER_URL     Kong Identity issuer
  CLIENT_ID      Kong Identity client ID
  CLIENT_SECRET  Kong Identity client secret

Run:  uv run --with httpx python client_1.py
"""

import os
import sys
import time
import uuid

import httpx


def env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        sys.exit(f"Missing {name}. Export it first (see Step 3, or source $WORKDIR/env.sh).")
    return value


GATEWAY = f"https://kong-dp.{env('AWS_DOMAIN')}"
AGENT_BASE = f"{GATEWAY}/a2a"
ISSUER_URL = env("ISSUER_URL")
CLIENT_ID = env("CLIENT_ID")
CLIENT_SECRET = env("CLIENT_SECRET")


class TokenSource:
    """Fetches a Kong Identity token and refreshes it shortly before it expires."""

    def __init__(self, http: httpx.Client):
        self.http = http
        self.token = None
        self.expires_at = 0.0

    def get(self) -> str:
        if self.token and time.time() < self.expires_at - 60:
            return self.token
        resp = self.http.post(
            f"{ISSUER_URL}/oauth/token",
            data={
                "grant_type": "client_credentials",
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "scope": "ai-gateway",
            },
        )
        resp.raise_for_status()
        body = resp.json()
        self.token = body["access_token"]
        self.expires_at = time.time() + int(body.get("expires_in", 900))
        return self.token


def agent_endpoint(card: dict) -> str:
    """The JSON-RPC URL the card advertises (Kong rewrites it to the gateway)."""
    for iface in card.get("supportedInterfaces", []):
        if iface.get("protocolBinding", "JSONRPC").upper() == "JSONRPC" and iface.get("url"):
            return iface["url"]
    return card.get("url") or AGENT_BASE


def texts_from_result(result: dict) -> list[str]:
    """Collect text parts from a Task (artifacts) or a Message result."""
    out = []
    if result.get("kind") == "message":
        return [p["text"] for p in result.get("parts", []) if "text" in p]
    task = result.get("task", result)
    for artifact in task.get("artifacts", []) or []:
        out += [p["text"] for p in artifact.get("parts", []) if "text" in p]
    message = result.get("message")
    if message:
        out += [p["text"] for p in message.get("parts", []) if "text" in p]
    return out


def main() -> None:
    with httpx.Client(timeout=60.0) as http:
        tokens = TokenSource(http)

        def headers() -> dict:
            return {"Authorization": f"Bearer {tokens.get()}"}

        card_resp = http.get(f"{AGENT_BASE}/.well-known/agent-card.json", headers=headers())
        card_resp.raise_for_status()
        card = card_resp.json()
        endpoint = agent_endpoint(card)
        print(f"Agent: {card.get('name')}  ({card.get('description', '')})")
        print(f"Skills: {', '.join(s.get('name', '') for s in card.get('skills', []))}")
        print(f"Endpoint from the card: {endpoint}")
        print("\nType a message, or 'quit' to exit.\n")

        while True:
            try:
                prompt = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if prompt.lower() in ("quit", "exit"):
                break
            if not prompt:
                continue
            payload = {
                "jsonrpc": "2.0",
                "id": str(uuid.uuid4()),
                "method": "message/send",
                "params": {
                    "message": {
                        "kind": "message",
                        "messageId": str(uuid.uuid4()),
                        "role": "user",
                        "parts": [{"kind": "text", "text": prompt}],
                    }
                },
            }
            resp = http.post(endpoint, json=payload, headers=headers())
            if resp.status_code != 200:
                print(f"Gateway returned {resp.status_code}: {resp.text[:300]}")
                continue
            body = resp.json()
            if "error" in body:
                print(f"Agent error: {body['error']}")
                continue
            for text in texts_from_result(body.get("result", {})) or ["(no text in the response)"]:
                print(f"Agent: {text}")


if __name__ == "__main__":
    main()
