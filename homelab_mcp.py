"""MCP server that lets an AI assistant check home lab services. Read-only by design."""

import os
import socket
import ssl
import sys
import time
import tomllib
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

TIMEOUT = 5
CERT_WARNING_DAYS = 14


def load_services(path: Path) -> dict[str, str]:
    """Read [services] from the config: name = "https://host" or "tcp://host:port"."""
    services = tomllib.loads(path.read_text("utf-8")).get("services", {})
    if not services:
        raise ValueError(f"{path}: no [services] defined")
    for name, url in services.items():
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https", "tcp"} or not parts.hostname:
            raise ValueError(f"{path}: {name} needs an http://, https:// or tcp:// address")
        if parts.scheme == "tcp" and not parts.port:
            raise ValueError(f"{path}: {name} needs a port")
    return services


def cert_days_left(host: str, port: int) -> int:
    context = ssl.create_default_context()
    with socket.create_connection((host, port), TIMEOUT) as sock:
        with context.wrap_socket(sock, server_hostname=host) as tls:
            expires = ssl.cert_time_to_seconds(tls.getpeercert()["notAfter"])
    return int((expires - time.time()) // 86400)


def check(name: str, url: str) -> dict:
    """Check one service. Failures are results, not exceptions."""
    parts = urlsplit(url)
    result = {"name": name, "up": False, "detail": "", "latency_ms": None}
    start = time.perf_counter()
    try:
        if parts.scheme == "tcp":
            socket.create_connection((parts.hostname, parts.port), TIMEOUT).close()
            result |= {"up": True, "detail": "port open"}
        else:
            try:
                with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
                    status = response.status
            except urllib.error.HTTPError as e:
                status = e.code
            # A login page answering 401 or 403 is a healthy service.
            result |= {"up": status < 500, "detail": f"HTTP {status}"}
        result["latency_ms"] = round((time.perf_counter() - start) * 1000)
        if parts.scheme == "https":
            days = cert_days_left(parts.hostname, parts.port or 443)
            result["cert_days_left"] = days
            if days < CERT_WARNING_DAYS:
                result["detail"] += f", certificate expires in {days} days"
    except OSError as e:  # refused, timed out, DNS, TLS
        result |= {"up": False, "detail": str(getattr(e, "reason", e))}
    return result


def build_server(services: dict[str, str]) -> MCPServer:
    server = MCPServer(
        "homelab",
        instructions="Reports the health of the user's home lab services. It cannot change them.",
    )

    @server.tool()
    def list_services() -> list[str]:
        """List the names of the configured home lab services."""
        return list(services)

    @server.tool()
    def check_services(names: list[str] | None = None) -> dict:
        """Check whether services are up, how fast they answer, and when HTTPS certificates expire.

        Pass service names from list_services, or nothing to check them all.
        """
        wanted = names or list(services)
        # Only configured names are accepted, so the model cannot probe arbitrary addresses.
        if unknown := [n for n in wanted if n not in services]:
            raise ToolError(f"Unknown services: {unknown}. Known: {list(services)}")
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(lambda n: check(n, services[n]), wanted))
        return {
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "down": [r["name"] for r in results if not r["up"]],
            "services": results,
        }

    return server


def main() -> None:
    path = Path(os.environ.get("HOMELAB_CONFIG", "services.toml"))
    try:
        services = load_services(path)
    except (OSError, ValueError) as e:
        sys.exit(f"homelab-mcp: {e}")
    build_server(services).run()


if __name__ == "__main__":
    main()
