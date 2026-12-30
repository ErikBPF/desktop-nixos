"""Native plugin discovery and isolated Web Push against a mock transport."""
import asyncio
import base64
import json
import os
from pathlib import Path
import sys

import httpx
from cryptography.hazmat.primitives.asymmetric import ec
from gateway.config import PlatformConfig
from gateway.platform_registry import platform_registry
from hermes_cli import plugins

assert os.getuid() == 10000
home = Path(os.environ["HERMES_HOME"])
(home / "config.yaml").write_text("plugins:\n  enabled: [conduit]\n")
plugins.discover_plugins()
entry = platform_registry.get("conduit")
assert entry and not entry.allow_update_command and entry.check_fn()
adapter = entry.adapter_factory(PlatformConfig())
assert not asyncio.run(adapter.verify_http_event_request("Bearer wrong"))[0]
assert asyncio.run(adapter.verify_http_event_request("Bearer " + os.environ["API_SERVER_KEY"]))[0]
assert asyncio.run(adapter.dispatch_http_event({"op": "hello"}))["ok"]

sender = sys.modules[adapter.__class__.__module__].sender
ops = sys.modules[adapter.__class__.__module__].ops
wp = sender.wp
endpoint = "https://ntfy.homelab.pastelariadev.com/upABcdEFgh1234?up=1"
key = ec.generate_private_key(ec.SECP256R1())
auth = os.urandom(16)
sub = {"endpoint": endpoint, "sid": wp.b64u_encode(os.urandom(16)), "did": "fixture",
       "auth": wp.b64u_encode(auth), "p256dh": wp.b64u_encode(wp.public_bytes_of(key))}
push = sender.cp.build("test", "hermes", ids={}, title="Synthetic", body="private", dedup_key="test")
sent = []


def receive(request):
    sent.append(request)
    return httpx.Response(307, headers={"Location": "https://other.invalid/"}, request=request)


sender.HTTP_TRANSPORT = httpx.MockTransport(receive)
# Vary one component at a time so the remaining checks cannot mask a regression.
host = "ntfy.homelab.pastelariadev.com"
invalid_endpoints = (
    endpoint.replace(host, "other.invalid"),
    endpoint.replace(host, host + ".invalid"),
    endpoint.replace(host, "name@" + host),
    endpoint.replace(host, host + ":8443"),
    endpoint.replace(host, host.replace(".", "x")),
    endpoint.replace("https:", "http:"),
    endpoint.replace("/up", "/../up"),
    endpoint.replace("/up", "/xx"),
    endpoint.replace("1234", "123"),
    endpoint.replace("1234", "12345"),
    endpoint.replace("1234", "123_"),
    endpoint.split("?")[0],
    endpoint.replace("?up=1", "?up=0"),
    endpoint + "&extra=x",
    endpoint + "#fragment",
    endpoint + "\n",
)
for bad in invalid_endpoints:
    altered = dict(sub, endpoint=bad)
    result = ops.handle({"op": "subscribe", "sub": altered}, home)
    assert result == {"ok": False, "error": "invalid_endpoint"}, "unexpected destination accepted"
assert ops.handle({"op": "subscribe", "sub": sub}, home)["ok"]
assert sender.post(sub, push).status == 0 and not sent
password = Path("/run/credentials/romozinha-ntfy/password")
for value in ("A" * 43, "B" * 43):
    replacement = password.with_suffix(".new")
    replacement.write_text(value)
    replacement.chmod(0o400)
    replacement.replace(password)
    assert sender.post(sub, push).status == 307
    assert len(sent) == 1, "unexpected retry or redirect"
    request = sent.pop()
    assert request.method == "POST" and str(request.url) == endpoint
    assert request.headers["authorization"] == "Basic " + base64.b64encode(("publisher:" + value).encode()).decode()
    assert request.headers["content-encoding"] == "aes128gcm"
    assert b"private" not in request.content
    assert json.loads(wp.decrypt(request.content, wp.private_bytes(key), auth))["t"] == "Synthetic"
    for bad in invalid_endpoints:
        assert sender.post(dict(sub, endpoint=bad), push).status == 0
        assert not sent, "publisher contacted an unapproved endpoint"
password.unlink()
password.write_text("C" * 43)
password.chmod(0o644)
assert sender.post(sub, push).status == 0 and not sent
password.write_text("<no value>")
password.chmod(0o400)
assert sender.post(sub, push).status == 0 and not sent
print("PASS Conduit adapter, destination, encryption, publisher rotation and redirect checks")
