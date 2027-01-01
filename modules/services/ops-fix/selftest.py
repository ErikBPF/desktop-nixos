#!/usr/bin/env python3
"""Stdlib self-check for the ops-fix runner policy (no docker, no root)."""
from __future__ import annotations

import importlib.util
import json
import multiprocessing
import pathlib
import socket
import struct
import sys
import tempfile
import time
from unittest.mock import Mock, patch

HERE = pathlib.Path(__file__).resolve().parent
RUNNER = HERE / "ops-fix-runner.py"


def load():
    spec = importlib.util.spec_from_file_location("ops_fix_runner", RUNNER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ops_fix_runner"] = mod
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


ALLOW = {"containers": {"prowlarr": "discovery"}}
OWNER = "319270715129856010"
PROPOSAL = {"action": "propose", "target": "prowlarr", "thread": "12345678901234567"}


def fixture(tmp):
    mod = load()
    mod.STATE_DIR = pathlib.Path(tmp)
    mod.APPROVER = OWNER
    mod.restart_container = Mock(return_value="running healthy")
    mod.container_status = Mock(return_value="running unhealthy")
    return mod


def propose(mod):
    reply = mod.handle(PROPOSAL, ALLOW)
    assert reply["ok"] and reply.get("ticket"), reply
    return dict(PROPOSAL, action="approve", ticket=reply["ticket"], actor=OWNER)


def test_validate():
    mod = load()
    for action in ("status", "propose", "approve", "diagnose", "refuse"):
        assert mod.validate(action, "prowlarr", ALLOW) is None
        assert mod.validate(action, "unlisted", ALLOW)
    for action in ("restart_container", "restart_unit", "shell"):
        assert mod.validate(action, "prowlarr", ALLOW)


def test_rate_limit():
    with tempfile.TemporaryDirectory() as tmp:
        mod = load()
        mod.STATE_DIR = pathlib.Path(tmp)
        assert mod.rate_limited("prowlarr", now=1000, state={"last_action": {}}) is False
        state = {"last_action": {"prowlarr": 900}}
        assert mod.rate_limited("prowlarr", now=1000, state=state) is True
        assert mod.rate_limited("prowlarr", now=900 + mod.MIN_INTERVAL + 1, state=state) is False


def test_direct_execution_and_bad_proposals_denied():
    with tempfile.TemporaryDirectory() as tmp:
        mod = fixture(tmp)
        for req in ({}, dict(PROPOSAL, action="restart_container"),
                    dict(PROPOSAL, action="status", target="other"),
                    dict(PROPOSAL, thread="123"), dict(PROPOSAL, thread=1),
                    dict(PROPOSAL, target="other"), dict(PROPOSAL, actor=OWNER)):
            assert not mod.handle(req, ALLOW)["ok"]
        mod.restart_container.assert_not_called()
        mod.container_status.assert_not_called()
        assert mod.handle({"action": "status", "target": "prowlarr"}, ALLOW)["ok"]


def test_approval_is_bound_once_and_audited():
    with tempfile.TemporaryDirectory() as tmp:
        mod = fixture(tmp)
        decision = propose(mod)
        assert not mod.handle(dict(PROPOSAL, thread="2" * 18), ALLOW)["ok"]
        for change in ({"actor": "9" * 18}, {"thread": "3" * 18}, {"ticket": "wrong"},
                       {"actor": int(OWNER)}, {"target": "other"}, {"action": "restart_container"}):
            assert not mod.handle(dict(decision, **change), ALLOW)["ok"]
        assert not mod.handle(decision, {"containers": {}})["ok"]
        mod.restart_container.assert_not_called()
        result = mod.handle(decision, ALLOW)
        assert result["ok"] and result["detail"] == "running healthy", result
        assert not mod.handle(decision, ALLOW)["ok"]
        assert mod.handle(PROPOSAL, ALLOW)["error"] == "rate limited"
        mod.restart_container.assert_called_once_with("prowlarr")
        audit = (mod.STATE_DIR / "audit.jsonl").read_text()
        assert decision["ticket"] not in audit and OWNER in audit
        assert all(json.loads(line)["target"] == "prowlarr" for line in audit.splitlines())


def test_expiry_and_read_only_decisions():
    with tempfile.TemporaryDirectory() as tmp:
        mod = fixture(tmp)
        with patch.object(mod.time, "monotonic", return_value=10) as clock:
            expired = propose(mod)
            clock.return_value = 310
            assert not mod.handle(expired, ALLOW)["ok"]
            for action in ("diagnose", "refuse"):
                decision = propose(mod)
                assert not mod.handle(expired, ALLOW)["ok"]
                assert mod.handle(dict(decision, action=action), ALLOW)["ok"]
                assert not mod.handle(decision, ALLOW)["ok"]
            mod.restart_container.assert_not_called()
            mod.container_status.assert_called_once_with("prowlarr")


def test_failed_restart_consumes_cooldown_without_leaks():
    with tempfile.TemporaryDirectory() as tmp:
        mod = fixture(tmp)
        decision = propose(mod)
        mod.restart_container.side_effect = RuntimeError("sensitive fixture")
        result = mod.handle(decision, ALLOW)
        assert not result["ok"] and "sensitive fixture" not in str(result)
        assert not mod.handle(decision, ALLOW)["ok"]
        mod.restart_container.assert_called_once_with("prowlarr")
        assert "sensitive fixture" not in (mod.STATE_DIR / "audit.jsonl").read_text()
        assert fixture(tmp).handle(PROPOSAL, ALLOW)["error"] == "rate limited"


def test_decision_rechecks_cooldown_and_corrupt_state_fails_closed():
    with tempfile.TemporaryDirectory() as tmp:
        mod = fixture(tmp)
        decision = propose(mod)
        path = mod.STATE_DIR / "state.json"
        path.write_text(json.dumps({"last_action": {"prowlarr": mod.time.time()}}))
        assert not mod.handle(decision, ALLOW)["ok"]
        path.write_text("invalid")
        assert not mod.handle(PROPOSAL, ALLOW)["ok"]
        path.unlink()
        assert not mod.handle(decision, ALLOW)["ok"]
        mod.restart_container.assert_not_called()


def test_status_and_diagnose_preserve_health_without_restart():
    with tempfile.TemporaryDirectory() as tmp:
        mod = fixture(tmp)
        for status in ("running", "running healthy", "running unhealthy", "running starting", "exited"):
            mod.container_status.return_value = status
            for request in ({"action": "status", "target": "prowlarr"},
                            dict(propose(mod), action="diagnose")):
                response = mod.handle(request, ALLOW)
                assert response == dict(ok=True, action=request["action"], target="prowlarr", detail=status)
        mod.restart_container.assert_not_called()


def test_approval_needs_current_unhealthy_state():
    with tempfile.TemporaryDirectory() as tmp:
        mod = fixture(tmp)
        for state in ("running healthy", "running", "exited", "starting", "running unhealthy extra"):
            decision = propose(mod)
            mod.container_status.return_value = state
            assert not mod.handle(decision, ALLOW)["ok"]
            assert not mod.handle(decision, ALLOW)["ok"]
        mod.container_status.side_effect = RuntimeError("sensitive fixture")
        result = mod.handle(propose(mod), ALLOW)
        assert not result["ok"] and "sensitive fixture" not in str(result)
        assert not mod.rate_limited("prowlarr")
        mod.restart_container.assert_not_called()


def test_peer_requires_argus_uid_and_private_pid_namespace():
    mod = load()
    mod._run = Mock(return_value="123")
    conn = Mock()
    for pid, uid in ((11, 0), (0, 10000), (11, 10001)):
        conn.getsockopt.return_value = struct.pack("iII", pid, uid, 10000)
        assert not mod.argus_peer(conn)
    mod._run.assert_not_called()
    conn.getsockopt.return_value = struct.pack("iII", 11, 10000, 10000)
    with patch.object(mod.os.path, "samefile", side_effect=[True, False]) as same:
        assert mod.argus_peer(conn)
        assert same.call_args_list[0].args == ("/proc/11/ns/pid", "/proc/123/ns/pid")
        assert same.call_args_list[1].args == ("/proc/123/ns/pid", "/proc/self/ns/pid")
    conn.getsockopt.assert_called_with(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("iII"))
    mod._run.assert_called_once_with(
        [mod.DOCKER, "inspect", "--type", "container", "-f",
         "{{if .State.Running}}{{.State.Pid}}{{end}}", "hermes-argus"], timeout=3)
    for pid in ("", "0", "-12", "123/invalid"):
        mod._run.return_value = pid
        assert not mod.argus_peer(conn)
    mod._run.return_value = "123"
    for results in ([False], [True, True], [FileNotFoundError()]):
        with patch.object(mod.os.path, "samefile", side_effect=results):
            assert not mod.argus_peer(conn)
    mod._run.side_effect = RuntimeError("inspect failed")
    assert not mod.argus_peer(conn)


def test_private_socket_round_trip():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        path = root / "ops.sock"
        policy = root / "allowlist.json"
        policy.write_text(json.dumps(ALLOW))
        mod = fixture(tmp)
        mod.load_allowlist = lambda: json.loads(policy.read_text())
        mod.argus_peer = Mock(side_effect=[False, True, True, True, True, True])
        server = multiprocessing.get_context("fork").Process(target=mod.serve, args=(str(path),))
        server.start()
        try:
            def send(payload):
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(2)
                    client.connect(str(path))
                    client.sendall(json.dumps(payload).encode() + b"\n")
                    return json.loads(client.makefile("rb").readline())

            for _ in range(100):
                if path.exists() and path.stat().st_mode & 0o777 == 0o660:
                    break
                time.sleep(0.02)
            assert path.stat().st_mode & 0o777 == 0o660
            assert not send(PROPOSAL)["ok"]  # Untrusted socket peer.
            proposal = send(PROPOSAL)
            assert proposal["ok"]
            refuse = dict(PROPOSAL, action="refuse", ticket=proposal["ticket"], actor=OWNER)
            assert send(refuse)["ok"]
            assert not send(refuse)["ok"]
            assert not send(dict(PROPOSAL, action="restart_container"))["ok"]
            policy.write_text('{"containers": {}}')
            assert not send(PROPOSAL)["ok"]
        finally:
            server.terminate()
            server.join(timeout=3)


def test_unhealthy_is_not_healthy():
    mod = load()
    mod._run = Mock(return_value="")
    mod.container_status = Mock(return_value="running unhealthy")
    with patch.object(mod.time, "sleep"), patch.object(mod.time, "monotonic", side_effect=[0, 1, 100]):
        try:
            mod.restart_container("prowlarr")
        except RuntimeError:
            pass
        else:
            raise AssertionError("unhealthy restart accepted")


def test_allowlist_shape():
    mod = load()
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp) / "a.json"
        path.write_text('{"containers": {"prowlarr": "discovery"}}')
        assert mod.load_allowlist(str(path))["containers"]["prowlarr"] == "discovery"
        path.write_text('{"containers": []}')
        assert mod.load_allowlist(str(path))["containers"] == {}
        path.write_text('{"containers": "nope"}')
        try:
            mod.load_allowlist(str(path))
        except ValueError:
            pass
        else:
            raise AssertionError("bad allowlist accepted")


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
    print("PASS ops-fix-selftest")


if __name__ == "__main__":
    main()
