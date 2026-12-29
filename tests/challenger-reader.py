"""Check the evaluated login service and both interactive credential paths."""
import json
import subprocess
from pathlib import Path

settings = json.loads(subprocess.check_output([
    "nix", "eval", "--json", ".#nixosConfigurations.challenger",
    "--apply", """host: let c = host.config; h = c.home-manager.users.erik; in {
      unit = h.systemd.user.services.secretspec-export.Service;
      shell = h.programs.zsh.initContent;
      secrets = builtins.mapAttrs (_: s: { inherit (s) key path mode owner; })
        (host.pkgs.lib.filterAttrs (k: _: builtins.match "openbao-github-token-reader-.*" k != null) c.sops.secrets);
    }""",
]))
unit = settings["unit"]
assert unit["Restart"] == "on-failure"
assert unit["RestartSec"] == "30s"
source = Path("modules/hosts/challenger/default.nix").read_text()
exporter = source.split("resolveDevSecrets = pkgs.writeShellApplication", 1)[1].split("secretspec export", 1)[0]
assert unit.get("RestartSteps") == 5 and unit.get("RestartMaxDelaySec") == "15min"
for field in ("role-id", "secret-id"):
    name = "github-token-reader-challenger-" + field
    path = "/run/secrets/openbao/" + name
    assert settings["secrets"]["openbao-" + name] == {
        "path": path, "key": "openbao_" + name.replace("-", "_"), "mode": "0400", "owner": "erik"}
    assert path in settings["shell"] and path in exporter
    key = settings["secrets"]["openbao-" + name]["key"]
    assert any(line.startswith(key + ": ENC[") for line in Path("secrets/sops/secrets.yaml").read_text().splitlines()), "missing encrypted input"
assert "github-token-reader-endeavour" not in settings["shell"]
print("PASS Challenger login")
