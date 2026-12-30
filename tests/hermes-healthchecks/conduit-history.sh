#!/usr/bin/env bash
# Run from the flake root. Both profiles live only in the container's tmpfs.
set -euo pipefail
image=$(nix eval --offline --impure --raw --expr '
  let
    cfg = (builtins.getFlake (toString ./.)).nixosConfigurations.discovery.config;
    mobile = cfg.virtualisation.oci-containers.containers.hermes-conduit;
    primary = cfg.services.hermes-agent-oci;
  in
    assert mobile.image == primary.image;
    assert mobile.ports == [];
    assert mobile.environmentFiles == ["/run/hermes-conduit/api.env"];
    assert mobile.environment.WEBHOOK_ENABLED == "false";
    assert cfg.services.hermes-conduit.hostDataDir != primary.hostDataDir;
    assert builtins.all (v: v == "${cfg.services.hermes-conduit.hostDataDir}:/opt/data" ||
      (builtins.match ".*:ro" v != null && builtins.match ".*:/opt/wiki.*" v == null)) mobile.volumes;
    mobile.image')
[[ $image =~ ^nousresearch/hermes-agent@sha256:[0-9a-f]{64}$ ]]
docker run --rm --pull=never --network none --read-only --user 10000:10000 \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp --tmpfs /opt/data:mode=1777 \
  -e HERMES_HOME=/opt/data -e HOME=/opt/data -e API_SERVER_KEY=synthetic-fixture-only \
  -i --entrypoint /opt/hermes/.venv/bin/python "$image" -B - < tests/hermes-healthchecks/conduit_history_probe.py
