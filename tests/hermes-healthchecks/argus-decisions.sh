#!/usr/bin/env bash
# No Discord, ntfy, Docker daemon or live runner is reachable from this fixture.
set -euo pipefail
image=$(nix eval --offline --raw .#nixosConfigurations.discovery.config.services.hermes-agent-oci-argus.image)
[[ $image =~ ^nousresearch/hermes-agent@sha256:[0-9a-f]{64}$ ]]
docker run --rm --network none --pull=never --read-only --user 10000:10000 \
  --tmpfs /tmp --tmpfs /opt/data:mode=1777 --cap-drop ALL --security-opt no-new-privileges \
  -e HERMES_HOME=/opt/data -e HOME=/opt/data -e OPS_FIX_MODE=approval \
  -v "$PWD/modules/hosts/discovery/hermes-plugins/ops-fix:/opt/data/plugins/ops-fix:ro" \
  -v "$PWD/modules/hosts/discovery/hermes-plugins/alert-dedupe:/opt/data/plugins/alert-dedupe:ro" \
  -v "$PWD/modules/services/ops-fix:/fixture:ro" \
  -i --entrypoint /opt/hermes/.venv/bin/python "$image" -B - < tests/hermes-healthchecks/argus_decision_probe.py
