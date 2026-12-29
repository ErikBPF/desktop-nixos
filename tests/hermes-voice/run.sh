#!/usr/bin/env bash
# Run from the flake root. The image must already be present locally.
set -euo pipefail
fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
nix eval --json .#nixosConfigurations.discovery.config.virtualisation.oci-containers.containers.hermes-agent \
  --apply 'c: { roots = c.environment.HERMES_WRITE_SAFE_ROOT; image = c.image; }' > "$fixture/container.json"
nix eval --json .#nixosConfigurations.discovery.config.services.hermes-agent-oci.settings \
  --apply 'c: { inherit (c) stt tts voice; }' > "$fixture/config.json"
speech=$(nix build --impure --no-link --print-out-paths --expr '
  let pkgs = (builtins.getFlake (toString ./.)).nixosConfigurations.discovery.pkgs;
  in import ./modules/hosts/discovery/_hermes-speech.nix {inherit pkgs;}')
image=$(jq -er .image "$fixture/container.json")
roots=$(jq -er .roots "$fixture/container.json")
podman run --rm --network none --read-only --pull=never --tmpfs /tmp \
  -e HERMES_WRITE_SAFE_ROOT="$roots" -e HERMES_HOME=/tmp/known -e HOME=/tmp/known \
  -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD/tests/hermes-voice/roundtrip.py:/fixture.py:ro" \
  -v "$speech:/opt/speech:ro" -v "$fixture/config.json:/config.json:ro" \
  --entrypoint /bin/sh "docker.io/$image" -ec '
    mkdir -p /tmp/known
    cp /config.json /tmp/known/config.yaml
    /opt/hermes/.venv/bin/python /fixture.py'
