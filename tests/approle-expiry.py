"""Check the Discovery integration, including the evaluated service and timer."""
from pathlib import Path
import subprocess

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
