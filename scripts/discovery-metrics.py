"""Publish closed-set metrics from two private, local Discovery reports."""

import json
import os
import stat
import tempfile
from pathlib import Path

EXPIRIES = ("later", "never", "expired", "due", "unknown")


def count(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError
    return value


def openbao(data, mtime):
    stamp = count(data["window_end_seconds"])
    responses = count(data["responses"])
    issue = data["approle_issuance"]
    events = {k: data[k] for k in ("denied", "errors", "policy_changes")}
    events["issuance"] = issue["successful_responses"]
    unknown = issue["without_estimate"]
    earliest = issue["earliest_review_seconds"]
    if not responses:
        if any(v is not None for v in (*events.values(), unknown, earliest)):
            raise ValueError
        # The observer cannot classify a quiet window. Preserve absent counts.
        return stamp, True, {}
    for value in events.values():
        count(value)
    if (
        events["denied"] > events["errors"]
        or events["errors"] + events["policy_changes"] + events["issuance"] > responses
        or count(unknown) > events["issuance"]
        or (earliest is None) != (unknown == events["issuance"])
        or (earliest is not None and not count(earliest))
    ):
        raise ValueError
    return stamp, not (events["errors"] or events["policy_changes"]), events


def harbor(data, mtime):
    rows = data["harbor"]
    if not isinstance(rows, list) or not rows:
        raise ValueError
    totals = dict.fromkeys(EXPIRIES, 0)
    healthy = True
    for row in rows:
        totals[row["expiry"]] += 1
        if row["collection"] != "fresh" or row["renewal"] not in ("ok", "unknown"):
            healthy = False
    return (
        mtime,
        healthy and not any(totals[k] for k in ("due", "expired", "unknown")),
        totals,
    )


def private(info, mode):
    if info.st_uid != os.geteuid() or info.st_mode != mode:
        raise ValueError


def read(path, parse):
    flags = os.O_NOFOLLOW | os.O_RDONLY
    directory = os.open(path, flags | os.O_DIRECTORY)
    try:
        private(os.fstat(directory), stat.S_IFDIR | 0o700)
        fd = os.open("latest.json", flags | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as report:
        info = os.fstat(fd)
        private(info, stat.S_IFREG | 0o600)
        if info.st_size > 1048576:
            raise ValueError
        return parse(json.load(report), int(info.st_mtime))


def render(root):
    lines = []
    for key, description in {
        "healthy": "Last observation passed collection and safety checks.",
        "timestamp_seconds": "Unix time of the last observation.",
        "events": "Classified events in the last OpenBao audit window.",
        "robots": "Harbor robot accounts by expiry status.",
    }.items():
        lines.append(f"# HELP homelab_observation_{key} {description}")
        lines.append(f"# TYPE homelab_observation_{key} gauge")
    for source, directory, parse, metric, label in (
        ("openbao", "openbao-audit-observation", openbao, "events", "kind"),
        ("harbor", "harbor-expiry-observation", harbor, "robots", "expiry"),
    ):
        try:
            stamp, healthy, counts = read(root / directory, parse)
            if not count(stamp):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            stamp, healthy, counts = 0, False, {}
        tags = f'source="{source}"'
        lines.append(f"homelab_observation_timestamp_seconds{{{tags}}} {stamp}")
        lines.append(f"homelab_observation_healthy{{{tags}}} {int(healthy)}")
        for key, value in counts.items():
            lines.append(
                f'homelab_observation_{metric}{{{tags},{label}="{key}"}} {value}'
            )
    return "\n".join(lines) + "\n"


def publish(target, output):
    private(target.parent.lstat(), stat.S_IFDIR | 0o755)
    with tempfile.NamedTemporaryFile(
        dir=target.parent, mode="w", delete_on_close=False
    ) as stage:
        stage.write(output)
        os.fchmod(stage.fileno(), 0o644)
        stage.close()
        os.replace(stage.name, target)


if __name__ == "__main__":
    output = render(Path("/var/lib"))
    publish(Path("/var/lib/node-exporter-textfile/discovery.prom"), output)
