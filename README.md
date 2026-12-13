# homelab-mcp

[![Tests](https://github.com/Beeaann/homelab-mcp/actions/workflows/test.yml/badge.svg)](https://github.com/Beeaann/homelab-mcp/actions/workflows/test.yml)

Ask your AI assistant "is anything down at home?" and get a real answer.

This is a small [MCP](https://modelcontextprotocol.io) server that checks the services in your home lab: whether they're up, how fast they respond, and when their HTTPS certificates expire.

## Set up

Needs Python 3.11 or newer.

```bash
git clone https://github.com/Beeaann/homelab-mcp
cd homelab-mcp
pip install -e .
cp services.example.toml services.toml   # then list your own services
```

```toml
[services]
jellyfin = "http://192.168.1.10:8096"
website = "https://example.com"
nas-ssh = "tcp://192.168.1.10:22"
```

Add it to Claude Code:

```bash
claude mcp add homelab --env HOMELAB_CONFIG=/full/path/to/services.toml -- homelab-mcp
```

Any other MCP client works too: run `homelab-mcp` over stdio with `HOMELAB_CONFIG` set.

## Tools

| Tool | What it does |
|---|---|
| `list_services` | Names of the services you configured |
| `check_services` | Status, response time and days left on the certificate, for all services or the ones named |

A service counts as up if it answers with anything below HTTP 500, so a login page returning 401 is healthy.

## What it can't do

It can't restart, change or log in to anything. It also only checks services in your config file, so the assistant can't use it to probe other addresses on your network.

A self-signed certificate is reported as down, because it fails verification.

## Tests

```bash
pip install -e ".[dev]"
pytest
```

One test starts the server and talks to it over a real MCP connection.
