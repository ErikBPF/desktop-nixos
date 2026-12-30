"""Readiness, rotation and liveness checks. Never report credentials or responses."""
import hmac
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
import urllib.request

ALIAS = "svc-homelab-iac-romozina-model-inference"
MODEL = "qwen4-basalt"
ENV = Path("/run/vault-agent/hermes-agent.env")


def require(condition):
    if not condition:
        raise ValueError("check failed")


def parse_key(lines, name="OPENAI_API_KEY"):
    require(not any(s != s.lstrip() and s.lstrip().partition("=")[0] == name
                    for s in lines))
    keys = [s.partition("=")[2] for s in lines if s.startswith(name + "=")]
    require(len(keys) == 1 and keys[0] and keys[0].isascii() and not any(c.isspace() for c in keys[0]))
    require(not any(s.lstrip().startswith("OPENCODE_GO_API_KEY=") for s in lines))
    return keys[0]


def credentials(lines):
    return parse_key(lines), parse_key(lines, "API_SERVER_KEY")


def rendered_keys():
    with os.fdopen(os.open(ENV, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o400 and st.st_uid == 0)
        return credentials(f.read().splitlines())


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("redirect refused")


def request(path, key):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    req = urllib.request.Request("http://127.0.0.1:4000" + path,
                                 headers={"Authorization": "Bearer " + key})
    with opener.open(req, timeout=4) as response:
        return json.load(response)


def authorize(key):
    info = request("/key/info", key)["info"]
    require(info["key_alias"] == ALIAS and not info.get("blocked") and info["models"] == [MODEL])
    require({item["id"] for item in request("/v1/models", key)["data"]} == {MODEL})


def docker(*args):
    return subprocess.check_output(["docker", *args], timeout=8, stderr=subprocess.DEVNULL)


def running_keys():
    env = docker("inspect", "--format", "{{json .Config.Env}}", "hermes-agent")
    return credentials(json.loads(env))


def restart():
    subprocess.run(["systemctl", "--no-block", "try-restart", "docker-hermes-agent.service"], check=True)


def gateway(state, age, model):
    require(model == MODEL and state["gateway_state"] == "running" and 0 <= age < 120)
    for platform in ("discord", "telegram"):
        require(state["platforms"][platform]["state"] == "connected")


def verify_config(expected, cmdline):
    require(cmdline.rstrip(b"\0").split(b"\0") == expected.encode().split())


def verify_runtime():
    pid = int(subprocess.check_output(
        ["systemctl", "show", "vault-agent.service", "-p", "MainPID", "--value"], timeout=5))
    require(pid > 1)
    verify_config(os.environ["EXPECTED_VAULT_COMMAND"], Path(f"/proc/{pid}/cmdline").read_bytes())
    mounts = json.loads(docker("inspect", "--format", "{{json .Mounts}}", "hermes-agent"))
    for category in ("meta", "research", "development"):
        require(any(m["Destination"] == "/opt/skills-" + category and not m["RW"]
                    and m["Source"] == os.environ["SKILL_ROOT"] + "/" + category for m in mounts))
    docker("exec", "--user", "10000", "hermes-agent", "test", "-r",
           "/opt/skills-development/homelab-repo-ops/SKILL.md")


def check(mode, keys):
    authorize(keys[0])
    if mode == "ready":
        return
    try:
        matches = all(hmac.compare_digest(a, b) for a, b in zip(keys, running_keys(), strict=True))
    except ValueError:
        matches = False
    if mode == "reconcile":
        if not matches:
            restart()
        return
    require(mode == "health" and matches)
    verify_runtime()
    status = docker("exec", "hermes-agent", "/opt/hermes/.venv/bin/python", "-B", "-c", """
import json,time
from ruamel.yaml import YAML
state=json.load(open('/opt/data/gateway_state.json'))
heartbeat=json.load(open('/opt/data/state/gateway.heartbeat'))
model=YAML(typ='safe').load(open('/opt/data/config.yaml'))['model']['default']
print(json.dumps([state,time.monotonic()-heartbeat['monotonic'],model]))
""")
    gateway(*json.loads(status))


if __name__ == "__main__":
    try:
        check(sys.argv[1], rendered_keys())
    except Exception:
        sys.exit("Romozina check failed: " + sys.argv[1])
