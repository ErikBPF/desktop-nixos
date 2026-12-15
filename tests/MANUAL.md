# Manual test suites

These suites need a live host, root, network, or a Nix evaluation. No gate runs
them. Run the listed command from the repository root on a suitable host.

The incident fixtures whose recovery is closed and verified sit here too: they
pin the host state, flake revisions and one-time repairs of that incident, so
they are re-run when the referenced host is rebuilt rather than on every pull
request. Contracts that drive a live script stay in CI: only fixtures pinned to a
finished incident moved here.

| Directory | Command | Prerequisite |
|---|---|---|
| `tests/alloy` | `pytest -q tests/alloy` | docker |
| `tests/alloy-containers` | `pytest -q tests/alloy-containers` | docker |
| `tests/apollo-host` | `pytest -q tests/apollo-host` | runtime state |
| `tests/apollo-worklab` | `pytest -q tests/apollo-worklab` | ssh host, network, root |
| `tests/argus-security` | `pytest -q tests/argus-security` | docker, network, root |
| `tests/cognee-recovery` | `pytest -q tests/cognee-recovery` | docker |
| `tests/dendritic-structure` | `pytest -q tests/dendritic-structure` | ssh host |
| `tests/desktop-file-managers` | `pytest -q tests/desktop-file-managers` | runtime state |
| `tests/endeavour-home-backup.nix` | `nix eval --impure --raw --file tests/endeavour-home-backup.nix` | nix eval |
| `tests/fail2ban-sshd-session` | `pytest -q tests/fail2ban-sshd-session` | nix eval |
| `tests/fleet-dns-lan` | `pytest -q tests/fleet-dns-lan` | nix eval |
| `tests/gpu-exchange` | `python3 -m unittest discover -s tests/gpu-exchange -p 'test_*.py'` | nix eval |
| `tests/harbor-host-auth` | `pytest -q tests/harbor-host-auth` | docker |
| `tests/harbor-iam-acceptance` | `pytest -q tests/harbor-iam-acceptance` | network |
| `tests/harbor-iam-preflight` | `pytest -q tests/harbor-iam-preflight` | ssh host, docker, network, root |
| `tests/harbor-version-reconcile` | `pytest -q tests/harbor-version-reconcile` | docker |
| `tests/herdr-worklab` | `pytest -q tests/herdr-worklab` | ssh host, nix eval, network |
| `tests/hermes-go-credentials` | `pytest -q tests/hermes-go-credentials` | network |
| `tests/host-integrity` | `nix eval --impure --raw --file tests/host-integrity/pilot-evaluate.nix` | nix eval |
| `tests/k3s-bootstrap-reproduction` | `nix eval --impure --raw --file tests/k3s-bootstrap-reproduction/evaluate.nix` | nix eval |
| `tests/kepler-bootstrap-maintenance` | `nix eval --impure --raw --file tests/kepler-bootstrap-maintenance/evaluate.nix` | nix eval |
| `tests/kepler-collision-recovery` | `bats tests/kepler-collision-recovery` | ssh host, docker |
| `tests/kepler-cp1-host-containment` | `nix eval --impure --raw --file tests/kepler-cp1-host-containment/evaluate.nix` | nix eval, network |
| `tests/kepler-reader-recovery` | `nix eval --impure --raw --file tests/kepler-reader-recovery/evaluate.nix` | nix eval |
| `tests/opencode-profiles` | `package=$(nix build --no-link --print-out-paths .#nixosConfigurations.endeavour.config.home-manager.users.erik.programs.opencode.package) && ponytail=$(nix build --no-link --print-out-paths --impure --expr 'let f = builtins.getFlake (toString ./.); ps = builtins.filter (p: builtins.isString p && f.inputs.nixpkgs.lib.hasInfix "opencode-ponytail-v2-" p) f.nixosConfigurations.endeavour.config.home-manager.users.erik.programs.opencode.settings.plugins; in assert builtins.length ps == 1; builtins.head ps') && rtk=$(nix build --no-link --print-out-paths --impure --expr 'let f = builtins.getFlake (toString ./.); in builtins.filter (p: (p.pname or "") == "rtk") f.nixosConfigurations.endeavour.config.home-manager.users.erik.home.packages') && export PATH="$rtk/bin:$PATH" && node tests/opencode-profiles/test_headers.mjs && node tests/opencode-profiles/test_plugins.mjs "$ponytail" && node --test tests/opencode-profiles/test_three_level_dispatch.mjs && OPENCODE_TEST_BINARY="$package/bin/opencode" python3 -m unittest discover -s tests/opencode-profiles -v` | nix build |
| `tests/opencode-work-provider` | `pytest -q tests/opencode-work-provider` | network |
| `tests/orion-audit` | `pytest -q tests/orion-audit` | nix eval |
| `tests/orion-main-guardrails` | `pytest -q tests/orion-main-guardrails` | nix eval, network |
| `tests/orion-upgrade-diagnostics` | `pytest -q tests/orion-upgrade-diagnostics` | ssh host |
| `tests/public-host-journal-telemetry` | `pytest -q tests/public-host-journal-telemetry` | nix eval |
| `tests/public-host-ssh` | `pytest -q tests/public-host-ssh` | nix eval |
| `tests/repository-scan` | `pytest -q tests/repository-scan` | Git and pytest, opt-in offline scanner fixtures |
| `tests/sbx` | `nix develop -c python -m unittest discover -s tests/sbx -p 'test_*.py' && nix build .#sbx --no-link && nix run .#sbx -- version` | nix build |
| `tests/servarr` | `pytest -q tests/servarr` | runtime state |
| `tests/servarr-exact-revision` | `pytest -q tests/servarr-exact-revision` | root |
| `tests/shell-aliases` | `pytest -q tests/shell-aliases` | runtime state |
| `tests/tmux-persistence` | `pytest -q tests/tmux-persistence` | network |
| `tests/tuicr` | `pytest -q tests/tuicr` | runtime state |
| `tests/wazuh-agent-canary` | `pytest -q tests/wazuh-agent-canary` | docker |
