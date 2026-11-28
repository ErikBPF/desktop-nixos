"""Execute the service startup gate against synthetic health responses."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).parents[2]
MODULE = ROOT / "modules/hosts/orion/strata-flash-next.nix"
READY = '{"status":"ok","service":"strata","loaded":true}'


def test_pqnld_requires_ready_strata_startup():
    module = MODULE.read_text()
    assert 'RequiredBy = ["pqnld-decisions.service"]' in module
    assert 'WantedBy = ["default.target"]' in module
    assert 'Wants = ["network-online.target" "pqnld-decisions.service"]' in module
    assert 'TimeoutStartSec = "10min"' in module
    assert 'ExecStartPost = pkgs.writeShellScript "wait-for-strata-ready"' in module


@pytest.mark.parametrize(
    ("body", "curl_exit", "expected_calls"),
    [
        (READY, 0, 1),
        ('{"status":"ok","service":"strata","loaded":false}', 0, 2),
        ('{"status":"ok","service":"other","loaded":true}', 0, 2),
        ('{"status":"ok","service":"strata"}', 0, 2),
        ('{"status":"starting","service":"strata","loaded":true}', 0, 2),
        ('{"status":"ok","service":"strata","loaded":1}', 0, 2),
        ('[{"status":"ok","service":"strata","loaded":true}]', 0, 2),
        ('not JSON', 0, 2),
        (READY, 22, 2),
        ('', 7, 2),
    ],
)
def test_startup_waits_for_loaded_model(tmp_path, body, curl_exit, expected_calls):
    match = re.search(
        r'ExecStartPost = pkgs.writeShellScript "wait-for-strata-ready" \'\'\n(.*?)\n        \'\';',
        MODULE.read_text(),
        re.DOTALL,
    )
    assert match, "Strata must gate successful startup on model readiness"
    script = textwrap.dedent(match[1])
    curl = tmp_path / "curl"
    curl.write_text(
        '#!/bin/sh\n'
        'count=0\n'
        '[ ! -e "$PROBE_COUNT" ] || read -r count < "$PROBE_COUNT"\n'
        'count=$((count + 1))\n'
        'printf "%s\\n" "$count" > "$PROBE_COUNT"\n'
        'if [ "$count" -eq 1 ]; then\n'
        '  printf "%s" "$PROBE_BODY"\n'
        '  exit "$PROBE_CURL_EXIT"\n'
        'fi\n'
        'printf "%s" "$PROBE_READY"\n'
    )
    curl.chmod(0o755)
    sleep = tmp_path / "sleep"
    sleep.write_text('#!/bin/sh\nprintf "wait\\n" >> "$PROBE_WAITS"\n')
    sleep.chmod(0o755)
    script = script.replace("${pkgs.curl}/bin/curl", str(curl))
    script = script.replace("${pkgs.jq}/bin/jq", shutil.which("jq"))
    script = script.replace("${pkgs.coreutils}/bin/sleep", str(sleep))
    script = script.replace("${flakeConfig.fleet.hosts.orion.tailscaleIp}", "127.0.0.1")
    count = tmp_path / "count"
    waits = tmp_path / "waits"
    subprocess.run(
        ["bash", "-eu", "-c", script],
        env={
            **os.environ,
            "PROBE_COUNT": str(count),
            "PROBE_WAITS": str(waits),
            "PROBE_BODY": body,
            "PROBE_CURL_EXIT": str(curl_exit),
            "PROBE_READY": READY,
        },
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    assert int(count.read_text()) == expected_calls
    assert (len(waits.read_text().splitlines()) if waits.exists() else 0) == expected_calls - 1
