"""Check the Discovery integration, including the evaluated service and timer."""
import os
import re
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

scenario = "Renew the isolated observer before collection"
feature = Path("modules/hosts/discovery/approle-expiry.feature")
assert feature.read_text().count("Scenario: " + scenario) == 1
expr = """
c: let
  service = c.systemd.services.approle-expiry;
  timer = c.systemd.timers.approle-expiry;
  credential = c.sops.secrets.openbao-expiry-observer;
in assert credential.owner == "root" && credential.mode == "0400";
   assert builtins.elem "timers.target" timer.wantedBy;
   assert timer.timerConfig.Persistent;
   assert builtins.elem "openbao-unseal.service" service.after;
   assert builtins.elem "openbao-unseal.service" service.wants;
   assert builtins.all (path: builtins.elem path service.serviceConfig.InaccessiblePaths) ["/run/secrets" "/run/secrets.d"];
   assert timer.timerConfig.OnCalendar == "*-*-* 00,06,12,18:25:00 UTC";
   assert service.serviceConfig.LoadCredential == "observer:/run/secrets/openbao-expiry-observer";
   assert service.serviceConfig.IPAddressDeny == "any";
   assert service.serviceConfig.IPAddressAllow == "localhost";
   assert builtins.match ".*-IB /nix/store/.*-approle-expiry[.]py" service.serviceConfig.ExecStart != null;
   service.preStart
"""
renew = subprocess.check_output([
    "nix", "eval", "--raw", ".#nixosConfigurations.discovery.config", "--apply", expr
], text=True)
assert "http://127.0.0.1:8200/v1/auth/token/renew-self" in renew
assert "CREDENTIALS_DIRECTORY/observer" in renew and "vault_root_token" not in renew
assert "--header @-" in renew and "--fail" in renew
print("PASS:", scenario)


scenario = "Reject failed renewal before polling"
assert feature.read_text().count("Scenario: " + scenario) == 1
requests = []


class Renewal(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        requests.append((self.path, self.headers.get("X-Vault-Token")))
        self.send_response(status)
        if truncated:
            self.send_header("Content-Length", "10")
        self.end_headers()


with tempfile.TemporaryDirectory() as directory, HTTPServer(("127.0.0.1", 0), Renewal) as server:
    Path(directory, "observer").write_text("fixture")
    script = renew.replace("127.0.0.1:8200", f"127.0.0.1:{server.server_port}")
    script = re.sub(r"/nix/store/[^ ]+/bin/curl", "curl", script)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for status, truncated in ((403, False), (307, False), (200, True), (200, False)):
            result = subprocess.run(["bash", "-euc", script], capture_output=True, timeout=15,
                                    env={"PATH": os.environ["PATH"], "CREDENTIALS_DIRECTORY": directory})
            assert requests.pop() == ("/v1/auth/token/renew-self", "fixture") and not requests
            assert (result.returncode == 0) == (status == 200 and not truncated), status
            assert b"fixture" not in result.stdout + result.stderr
    finally:
        server.shutdown()
print("PASS:", scenario)
