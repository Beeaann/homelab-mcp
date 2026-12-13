import asyncio
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import homelab_mcp as h


@pytest.fixture(scope="module")
def web():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(int(self.path.strip("/")))
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        yield s.getsockname()[1]  # bound but not listening, so connections are refused


@pytest.mark.parametrize("status, up", [(200, True), (401, True), (404, True), (503, False)])
def test_http_status(web, status, up):
    result = h.check("x", f"http://{web}/{status}")
    assert (result["up"], result["detail"]) == (up, f"HTTP {status}")


def test_tcp_open_and_closed(web, closed_port):
    assert h.check("x", f"tcp://{web}")["up"] is True
    assert h.check("x", f"tcp://127.0.0.1:{closed_port}")["up"] is False
    assert h.check("x", f"http://127.0.0.1:{closed_port}/")["up"] is False


@pytest.mark.parametrize("days, warns", [(5, True), (60, False)])
def test_expiring_certificate_is_reported(monkeypatch, days, warns):
    class Response:
        status = 200
        __enter__ = lambda self: self
        __exit__ = lambda *a: None

    monkeypatch.setattr(h.urllib.request, "urlopen", lambda *a, **k: Response())
    monkeypatch.setattr(h, "cert_days_left", lambda *a: days)
    result = h.check("x", "https://example.com")
    assert result["cert_days_left"] == days
    assert ("expires" in result["detail"]) is warns


@pytest.mark.parametrize(
    "body", ["", '[services]\na = "ftp://x"', '[services]\na = "tcp://x"', '[services]\na = "http://"']
)
def test_bad_config_is_rejected(tmp_path, body):
    path = tmp_path / "s.toml"
    path.write_text(body, "utf-8")
    with pytest.raises(ValueError):
        h.load_services(path)


def test_example_config_is_valid():
    assert len(h.load_services(Path(__file__).with_name("services.example.toml"))) == 4


def test_over_real_mcp_connection(web, tmp_path):
    """Start the server the way an MCP client does and call its tools."""
    config = tmp_path / "s.toml"
    config.write_text(f'[services]\ngood = "http://{web}/200"\nbad = "http://{web}/500"', "utf-8")

    async def talk():
        params = StdioServerParameters(
            command=sys.executable,
            args=[h.__file__],
            env={**os.environ, "HOMELAB_CONFIG": str(config)},
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            everything = await session.call_tool("check_services", {})
            unknown = await session.call_tool("check_services", {"names": ["http://evil"]})
            return everything, unknown

    everything, unknown = asyncio.run(talk())
    assert '"down"' in everything.content[0].text and "bad" in everything.content[0].text
    assert not everything.is_error
    assert unknown.is_error and "Unknown services" in unknown.content[0].text
