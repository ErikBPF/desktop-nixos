"""Record thread reuse after the gateway has loaded its Discord adapter."""
import json
import os
from pathlib import Path

MARKER = Path("/opt/data/state/argus-reuse.json")


def handle(event_type, context):
    from hermes_plugins.alert_dedupe import install_thread_reuse

    if install_thread_reuse():
        # Match gateway_state.json using Linux process start ticks (stat field 22).
        start = int(Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19])
        MARKER.write_text(json.dumps([os.getpid(), start]))
