"""Archive bot-only recovery threads after checking current Grafana rule state."""
import base64
from datetime import datetime, timezone
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

BOT = "1532710143517659356"
INCIDENTS = "1521191614846865568"
PAIR = {"authentik-offsite-aging", "authentik-offsite-rpo-breached"}


def inactive(rules, now):
    return {r["uid"]: datetime.fromisoformat(r["lastEvaluation"]).timestamp() + 300 for r in rules
            if r["state"] == "inactive" and r["health"] == "ok" and r["isPaused"] is False
            and 0 <= (now - datetime.fromisoformat(r["lastEvaluation"])).total_seconds() < 300}


def safe(messages, clear):
    if not 0 < len(messages) < 100 or any(m.get("pinned") or m["author"]["id"] != BOT for m in messages):
        return False
    match = re.match(r"resolved · ([a-zA-Z0-9_-]+) · .+ · since \d{4}-\d\d-\d\d \d\d:\d\d UTC(?:\n|$)",
                     messages[0]["content"])
    if not match:
        return False
    uid = match[1]
    expected = PAIR if uid in PAIR else {uid}
    for message in messages:
        header = re.match(r"(?:repeat #\d+|new episode #\d+|resolved) · ([^ ]+) · ", message["content"])
        if header and header[1] not in expected:
            return False
    return all(clear.get(rule, 0) > time.time() for rule in expected)


def reconcile(clear, apply):
    import requests

    def api(path, method="GET", **kwargs):
        response = requests.request(method, "https://discord.com/api/v10/" + path,
                                    headers={"Authorization": "Bot " + os.environ["DISCORD_BOT_TOKEN"]},
                                    timeout=10, allow_redirects=False, **kwargs)
        response.raise_for_status()
        return response.json()

    for thread in api("guilds/1487679732215578774/threads/active")["threads"]:
        if (thread["parent_id"] != INCIDENTS or thread["owner_id"] != BOT
                or thread["thread_metadata"]["locked"] or thread["flags"] & 2):
            continue
        path = "channels/" + thread["id"]
        messages = api(path + "/messages?limit=100")
        if not safe(messages, clear) or messages[0]["id"] != thread["last_message_id"]:
            continue
        current = api(path)
        if current["last_message_id"] != messages[0]["id"] or current["thread_metadata"]["locked"] or current["flags"] & 2:
            continue
        # Reading Discord can outlast the remaining evaluation window.
        if not safe(messages, clear):
            continue
        if apply:
            updated = api(path, "PATCH", json={"archived": True})
            if not updated["thread_metadata"]["archived"]:
                raise RuntimeError("Discord did not archive the thread")
        print("archived" if apply else "eligible", thread["id"])


def main():
    if sys.argv[0] == "-":
        reconcile(json.loads(sys.argv[2]), sys.argv[1] == "apply")
        return
    if sys.argv[1:] not in ([], ["--apply"]):
        raise SystemExit("usage: argus-reconcile.py [--apply]")
    data = json.loads(subprocess.check_output([
        "kubectl", "--kubeconfig", str(Path.home() / ".kube/homelab-lan.yaml"),
        "--request-timeout=15s", "-n", "monitoring", "get", "secret", "monitoring-secrets", "-o", "json"
    ]))["data"]
    auth = b":".join(base64.b64decode(data["GRAFANA_ADMIN_" + key]) for key in ("USER", "PASSWORD"))
    conn = HTTPSConnection("grafana.homelab.pastelariadev.com", timeout=15)
    conn.request("GET", "/api/prometheus/grafana/api/v1/rules",
                 headers={"Authorization": "Basic " + base64.b64encode(auth).decode()})
    response = conn.getresponse()
    if response.status != 200:
        raise SystemExit("Grafana rule inventory unavailable")
    inventory = json.load(response)
    if inventory["status"] != "success" or inventory.get("warnings"):
        raise SystemExit("Incomplete Grafana inventory")
    groups = inventory["data"]["groups"]
    clear = inactive((r for group in groups for r in group["rules"]), datetime.now(timezone.utc))
    if not clear:
        return
    # Only rule IDs and expirations cross SSH. Discord credentials remain in the bot container.
    command = ["docker", "exec", "-i", "hermes-argus", "python", "-",
               "apply" if sys.argv[1:] else "preview", json.dumps(clear, separators=(",", ":"))]
    with Path(__file__).open() as script:
        subprocess.run(["ssh", "-o", "BatchMode=yes", "discovery", shlex.join(command)],
                       check=True, timeout=90, stdin=script)


if __name__ == "__main__":
    main()
