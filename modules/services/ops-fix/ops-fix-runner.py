#!/usr/bin/env python3
"""Minimal host-side action runner for Argus (Cleytin).

Listens on a Unix socket, accepts one JSON request per connection, and executes
only the actions and targets in the allowlist file. No shell, no free-form
commands, no network. The trusted Argus adapter authenticates Discord clicks.
Only that adapter receives the ticket and the private socket mount.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import secrets
import socket
import struct
import subprocess
import sys
import time

SOCKET = os.environ.get("OPS_FIX_SOCKET", "/run/ops-fix/ops.sock")
DOCKER = os.environ.get("OPS_FIX_DOCKER", "docker")
ALLOWLIST = os.environ.get("OPS_FIX_ALLOWLIST", "/etc/ops-fix/allowlist.json")
STATE_DIR = pathlib.Path(os.environ.get("OPS_FIX_STATE", "/var/lib/ops-fix"))
MIN_INTERVAL = int(os.environ.get("OPS_FIX_MIN_INTERVAL", "1800"))
APPROVER = os.environ.get("OPS_FIX_APPROVER_ID", "")
# The server is serial. Restarting it deliberately invalidates every pending ticket.
PENDING: dict[str, tuple[str, str, float]] = {}
VERIFY_SECONDS = int(os.environ.get("OPS_FIX_VERIFY_SECONDS", "60"))


def load_allowlist(path: str = ALLOWLIST) -> dict:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    containers = data.get("containers") or {}
    if not isinstance(containers, dict):
        raise ValueError("allowlist.containers must be an object")
    return {"containers": {str(k): str(v) for k, v in containers.items()}}


def validate(action: str, target: str, allowlist: dict) -> str | None:
    if action not in ("status", "propose", "approve", "refuse", "diagnose"):
        return "action not allowed"
    if target not in allowlist["containers"]:
        return "target not allowlisted"
    return None


def _state_path() -> pathlib.Path:
    return STATE_DIR / "state.json"


def read_state() -> dict:
    try:
        state = json.loads(_state_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"last_action": {}}
    if not isinstance(state.get("last_action"), dict):
        raise ValueError("invalid cooldown state")
    return state


def rate_limited(target: str, now: float | None = None, state: dict | None = None) -> bool:
    now = time.time() if now is None else now
    state = read_state() if state is None else state
    entry = state.get("last_action", {}).get(target)
    if entry is None:
        return False
    return (now - float(entry)) < MIN_INTERVAL


def reserve_restart(target: str) -> None:
    now = time.time()
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state = read_state()
    state.setdefault("last_action", {})[target] = now
    tmp = _state_path().with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, _state_path())


def audit(target: str, thread: str, action: str, result: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    event = {"ts": time.time(), "target": target, "thread": thread, "action": action, "result": result}
    if action != "propose":
        event["actor"] = APPROVER
    with (STATE_DIR / "audit.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event) + "\n")


def _run(argv: list[str], timeout: int = 30) -> str:
    proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError("docker command failed")
    return proc.stdout.strip()


def container_status(target: str) -> str:
    return _run([
        DOCKER, "inspect", "-f",
        "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}", target,
    ])


def restart_container(target: str) -> str:
    _run([DOCKER, "restart", target], timeout=90)
    deadline = time.monotonic() + VERIFY_SECONDS
    status = ""
    while time.monotonic() < deadline:
        try:
            status = container_status(target)
        except Exception:
            status = "inspect-failed"
        if status in ("running", "running healthy"):
            return status
        time.sleep(2)
    raise RuntimeError("restart health check failed")


def handle(request: dict, allowlist: dict) -> dict:
    if not all(isinstance(value, str) for value in request.values()):
        return {"ok": False, "error": "invalid request"}
    action = request.get("action", "")
    target = request.get("target", "")
    error = validate(action, target, allowlist)
    if error:
        return {"ok": False, "error": error}
    base = {"action": action, "target": target}
    thread = request.get("thread", "")
    try:
        if action == "status":
            if request != base:
                return {"ok": False, "error": "invalid status request"}
            return dict(base, ok=True, detail=container_status(target))

        if not re.fullmatch(r"[0-9]{17,20}", thread) or not re.fullmatch(r"[0-9]{17,20}", APPROVER):
            return {"ok": False, "error": "invalid thread or approver"}
        pending = PENDING.get(target)
        now = time.monotonic()
        if pending and now >= pending[2]:
            del PENDING[target]
            audit(target, pending[0], "propose", "expired")
            pending = None
        if action == "propose":
            if request != dict(base, thread=thread):
                return {"ok": False, "error": "invalid proposal"}
            if pending:
                return {"ok": False, "error": "already pending"}
            if rate_limited(target):
                return {"ok": False, "error": "rate limited"}
            ticket = secrets.token_urlsafe(24)
            audit(target, thread, action, "pending")
            PENDING[target] = (thread, ticket, now + 300)
            return dict(base, ok=True, ticket=ticket)

        if not pending or request != dict(base, thread=pending[0], ticket=pending[1], actor=APPROVER):
            return {"ok": False, "error": "invalid or expired decision"}
        del PENDING[target]
        if action == "refuse":
            audit(target, thread, action, "refused")
            return dict(base, ok=True, detail="refused")
        if action == "approve":
            if rate_limited(target):
                audit(target, thread, action, "rate limited")
                return {"ok": False, "error": "rate limited"}
            # A delayed click must not restart a recovered or unverifiable service.
            try:
                status = container_status(target)
            except Exception:
                status = None
            if status != "running unhealthy":
                audit(target, thread, action, "unhealthy state not confirmed")
                return {"ok": False, "error": "unhealthy state not confirmed"}
            # Charge before restart, including failed attempts and lost replies.
            reserve_restart(target)
        audit(target, thread, action, "started")
        try:
            detail = restart_container(target) if action == "approve" else container_status(target)
        except Exception:
            audit(target, thread, action, "failed")
            raise
        audit(target, thread, action, "completed")
        return dict(base, ok=True, detail=detail)
    except Exception:
        return dict(base, ok=False, error="operation failed")


def argus_peer(conn: socket.socket) -> bool:
    # Other Hermes containers share this UID. Only the private Argus PID namespace qualifies.
    try:
        creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"))
        pid, uid, _ = struct.unpack("iII", creds)
        if pid <= 0 or uid != 10000:
            return False
        init = _run([DOCKER, "inspect", "--type", "container", "-f",
                     "{{if .State.Running}}{{.State.Pid}}{{end}}", "hermes-argus"], timeout=3)
        if not re.fullmatch(r"[1-9][0-9]*", init):
            return False
        namespace = f"/proc/{init}/ns/pid"
        return (os.path.samefile(f"/proc/{pid}/ns/pid", namespace)
                and not os.path.samefile(namespace, "/proc/self/ns/pid"))
    except (OSError, RuntimeError, ValueError, struct.error, subprocess.SubprocessError):
        return False


def serve(socket_path: str = SOCKET) -> None:
    path = pathlib.Path(socket_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    os.chmod(path, 0o660)
    server.listen(4)
    while True:
        conn, _ = server.accept()
        with conn:
            try:
                conn.settimeout(10)
                raw = b""
                while b"\n" not in raw and len(raw) < 4096:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                if not argus_peer(conn):
                    response = {"ok": False, "error": "untrusted peer"}
                else:
                    request = json.loads(raw.split(b"\n", 1)[0] or b"{}")
                    response = handle(request if isinstance(request, dict) else {}, load_allowlist())
            except Exception:
                response = {"ok": False, "error": "bad request or unavailable policy"}
            try:
                conn.sendall((json.dumps(response) + "\n").encode("utf-8"))
            except OSError:
                pass  # The caller may disconnect during Docker verification.


if __name__ == "__main__":
    try:
        serve(sys.argv[1] if len(sys.argv) > 1 else SOCKET)
    except KeyboardInterrupt:
        pass
