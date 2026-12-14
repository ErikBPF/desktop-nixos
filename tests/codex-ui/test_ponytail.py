"""Exercise the Home Manager Ponytail hook in disposable Codex homes."""

import os
from pathlib import Path
import shutil
import subprocess


ROOT = Path(__file__).resolve().parents[2]
PROBE = r'''
let
  f = builtins.getFlake (toString ./.);
  c = f.nixosConfigurations.endeavour;
  h = c.config.home-manager.users.erik;
  plugin = f.inputs.ponytail;
  version = (builtins.fromJSON (builtins.readFile "${plugin}/.codex-plugin/plugin.json")).version;
in c.pkgs.writeShellScript "test-codex-activation" ''
  set -euo pipefail
  run() { "$@"; }
  activate() {
    ${h.home.activation.installCodexPonytail.data}
  }
  for mode in clean old; do
    export HOME="$PWD/$mode"
    export CODEX_HOME="$HOME/.codex"
    mkdir -p "$CODEX_HOME"
    echo 'model = "example"' > "$CODEX_HOME/config.toml"
    if [[ "$mode" == old ]]; then
      # The upstream marketplace registers a URL. Simulate a failed first download.
      ${c.pkgs.lib.getExe h.programs.codex-profile.package.package} plugin marketplace add ${plugin}
    fi
    for attempt in 1 2; do
      activate
      cmp "${plugin}/.codex-plugin/plugin.json" "$CODEX_HOME/plugins/cache/ponytail/ponytail/${version}/.codex-plugin/plugin.json"
      grep -q 'model = "example"' "$CODEX_HOME/config.toml"
    done
  done
''
'''


def test_ponytail_offline_activation(tmp_path):
    probe = subprocess.check_output([
        "nix", "build", "--no-link", "--print-out-paths", "--impure", "--expr", PROBE,
    ], text=True, cwd=ROOT).strip()
    # Some CI runners restrict user namespaces. Always deny Git network transports.
    isolate = ["unshare", "-Urn"]
    if not shutil.which("unshare") or subprocess.run([*isolate, "true"]).returncode:
        isolate = []
    subprocess.run([*isolate, probe], check=True, cwd=tmp_path,
                   env={"PATH": os.environ["PATH"], "GIT_ALLOW_PROTOCOL": "file"})
