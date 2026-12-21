# Python setup for the sample agents

The two sample programs in this folder run with [uv](https://docs.astral.sh/uv/), which fetches their dependencies into a cached environment. There's no virtual environment to create by hand.

| File | What it is | Run it with |
|---|---|---|
| [`server_1.py`](server_1.py) | The A2A "hello world" agent that Step 4 runs locally and deploys to AgentCore | `uv run --python 3.13 --with "a2a-sdk[all]" --with uvicorn python server_1.py` |
| [`client_1.py`](client_1.py) | A second agent that gets a Kong Identity token and talks to the first one through Kong | `uv run --python 3.13 --with httpx python client_1.py` |

Run both from this folder (`code/a2a`).

## Check the setup

```bash
uv --version
uv run --python 3.13 --with "a2a-sdk[all]" python -c "import a2a.helpers, a2a.server.routes.agent_card_routes; print('a2a-sdk OK')"
```

`server_1.py` needs the **1.x** A2A SDK (`a2a.helpers`, `a2a.server.routes`). If the import fails with `No module named 'a2a.helpers'`, something pinned the 0.3 SDK. The AgentCore template does this, which is why Step 4 replaces its `pyproject.toml`.

## Environment for `client_1.py`

The client reads the values from Steps 1 and 3:

```bash
source $HOME/kong-aws-guide/env.sh    # AWS_DOMAIN, ISSUER_URL, CLIENT_ID, CLIENT_SECRET
```

It refreshes its token before it expires, so you can leave it running through a demo.
