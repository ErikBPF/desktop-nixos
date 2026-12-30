#!/usr/bin/env bash
# Run from the flake root. Use the local pinned OCI image and synthetic credentials only.
set -euo pipefail
image=$(nix eval --raw .#nixosConfigurations.discovery.config.services.hermes-agent-oci.image)
plugin=$(nix build --impure --no-link --print-out-paths --expr '
  let
    host = (builtins.getFlake (toString ./.)).nixosConfigurations.discovery;
    cfg = host.config;
    volumes = cfg.virtualisation.oci-containers.containers.hermes-agent.volumes;
    plugin = import ./modules/hosts/discovery/_conduit-push.nix {inherit (host) pkgs;};
  in
    assert builtins.elem "conduit" cfg.services.hermes-agent-oci.settings.plugins.enabled;
    assert builtins.elem "${plugin}:/opt/data/plugins/conduit:ro" volumes;
    assert builtins.elem "/run/romozinha-ntfy:/run/credentials/romozinha-ntfy:ro" volumes;
    assert builtins.elem "d /run/romozinha-ntfy 0710 root hermes -" cfg.systemd.tmpfiles.rules;
    plugin')
podman run --rm --pull=never --network none --read-only --user 10000:10000 \
  --tmpfs /tmp --tmpfs /opt/data:mode=1777 \
  --tmpfs /run/credentials/romozinha-ntfy:mode=1777 \
  -e HERMES_HOME=/opt/data -e HOME=/opt/data -e API_SERVER_KEY=synthetic-fixture-only \
  -v "$plugin:/opt/data/plugins/conduit:ro" -i --entrypoint /opt/hermes/.venv/bin/python \
  "docker.io/$image" -B - < tests/hermes-healthchecks/conduit_push_probe.py
