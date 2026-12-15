"""Summarize a sanitized audit window without reading host logs."""

import json
import sys
from collections import Counter

# Required keys for hosts using modules/security/audit.nix.
EXPECTED = {
    "auth_config",
    "shadow_changes",
    "passwd_changes",
    "group_changes",
    "sudoers_changes",
    "sudo_log",
}


def summarize(data):
    if not isinstance(data, dict) or data.keys() - {
        "segments",
        "lost",
        "watch_keys",
        "delivery_gap",
    }:
        raise ValueError
    lost = data.get("lost")
    if lost is not None and (type(lost) is not int or lost < 0):
        raise ValueError
    gap = data.get("delivery_gap")
    if gap is not None and not isinstance(gap, bool):
        raise ValueError
    keys = data.get("watch_keys")
    if keys is not None and (
        not isinstance(keys, list) or not all(isinstance(k, str) for k in keys)
    ):
        raise ValueError
    counts = Counter()
    segments = data.get("segments", [])
    if not isinstance(segments, list):
        raise TypeError
    for segment in segments:
        if not isinstance(segment, list) or set(segment) - {
            "denied",
            "policy_change",
            "other",
        }:
            raise ValueError
        counts.update(segment)
    return {
        "denied": counts["denied"] if counts else None,
        "policy_changes": counts["policy_change"] if counts else None,
        "delivery_gap": gap,
        "lost": lost,
        "missing_watch_keys": sorted(EXPECTED.difference(keys))
        if keys is not None
        else None,
    }


try:
    print(json.dumps(summarize(json.load(sys.stdin))))
except (ValueError, TypeError):
    sys.exit("Invalid projected audit evidence")
