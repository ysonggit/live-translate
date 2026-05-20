"""Quick smoke test: verify DashScope API key + endpoint work."""
from dotenv import load_dotenv
load_dotenv()

import dashscope
import os

print(f"HTTP endpoint:  {dashscope.base_http_api_url}")
print(f"WS endpoint:    {dashscope.base_websocket_api_url}")
print(f"API key:        {dashscope.api_key or os.environ.get('DASHSCOPE_API_KEY', '(not set)')[:8]}...")

# Test 1: simple HTTP call to list models (or a cheap completion)
from dashscope import Generation

print("\n--- Test: HTTP API (Generation.call) ---")
try:
    resp = Generation.call(
        model="qwen-turbo",
        messages=[{"role": "user", "content": "Say hello in German"}],
        max_tokens=20,
    )
    print(f"Status: {resp.status_code}")
    if resp.status_code == 200:
        print(f"Response: {resp.output.text}")
    else:
        print(f"Error: {resp.code} - {resp.message}")
except Exception as e:
    print(f"Exception: {e}")

# Test 2: WebSocket endpoint connectivity
print("\n--- Test: WebSocket endpoint ---")
import ssl
import socket
from urllib.parse import urlparse

ws_url = dashscope.base_websocket_api_url
parsed = urlparse(ws_url)
host = parsed.hostname
port = parsed.port or 443
print(f"Connecting to {host}:{port} ...")
try:
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=5) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as ssock:
            print(f"TLS OK: {ssock.version()}")
except Exception as e:
    print(f"Connection failed: {e}")
