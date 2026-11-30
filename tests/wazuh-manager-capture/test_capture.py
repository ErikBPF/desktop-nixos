"""Behavioral controller contract; no cluster, credentials or ZFS required."""
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "capture", Path(__file__).parents[2] / "modules/hosts/kepler/_wazuh-manager-capture.py"
)
controller = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(controller)


class API:
    def __init__(self, events):
        self.events = events
        self.fail_stop = False
        self.fail_recovery = False
        self.conflicts = set()
        self.restore_conflicts = set()
        self.unresolved = set()
        self.unready = set()
        self.restored = []

    def preflight(self):
        self.events.append("preflight")
        return ({"master": "uid-master", "worker": "uid-worker"},
                {"master": "rev-master", "worker": "rev-worker"},
                {"master": "sts-master", "worker": "sts-worker"})

    def restore(self, owned, attempts, uids=None):
        roles = [role for role in controller.MANAGERS
                 if role in owned or role in attempts]
        failed = [role for role in roles if role in self.restore_conflicts]
        unresolved = [role for role in roles if role in self.unresolved]
        verify = [role for role in roles if role not in failed and role not in unresolved]
        if verify:
            self.scale(1, verify)
        return verify, unresolved, failed

    def ready_roles(self, roles):
        return [role for role in roles if role not in self.unready]

    def scale(self, replicas, roles=controller.MANAGERS, versions=None):
        self.events.append(f"scale:{replicas}")
        if replicas == 0 and any(role in self.conflicts for role in roles):
            raise controller.Conflict("operator changed the replica count")
        if replicas == 1:
            self.restored.extend(roles)
        if replicas == 0 and self.fail_stop:
            raise RuntimeError("stop failed")
        if replicas == 1 and self.fail_recovery:
            raise RuntimeError("restore failed")

    def wait_stopped(self):
        self.events.append("stopped")

    def wait_ready(self, roles=controller.MANAGERS):
        self.events.append("ready")


class Storage:
    def __init__(self, events):
        self.events = events
        self.intent = None
        self.marker = None
        self.fail_snapshot = False
        self.selected = None
        self.published = False
        self.abandoned = False
        self.retry_receipts = []
        self.cleaned = False
        self.fail_invalidation = set()
        self.attempts = []

    def retry_pending(self, transport, on_receipt=None):
        self.events.append("retry-pending")
        for receipt in self.retry_receipts:
            if on_receipt is not None:
                on_receipt(receipt)

    def begin_delivery(self, index_capture):
        self.selected = index_capture

    def abandon_delivery(self):
        self.abandoned = True
        self.selected = None

    def archive_published(self):
        return self.published

    def discard_incomplete(self):
        self.events.append("discard-incomplete")

    def deliver_current(self, transport, on_receipt=None):
        receipt = transport.assemble(self.output / "managers" / self.capture_id,
                                     self.selected)
        if on_receipt is not None:
            on_receipt(receipt)
        return receipt

    def prepare(self):
        self.events.append("capacity")

    def save_intent(self, identities, versions=None, uids=None):
        self.intent = {"identities": identities, "versions": versions,
                       "uids": uids,
                       "scaled_down": [], "recovered": [], "attempts": {}}
        self.events.append("intent")

    def mark_recovered(self, role):
        self.intent["scaled_down"] = [item for item in self.intent.get("scaled_down", [])
                                      if item != role]
        self.intent.setdefault("attempts", {}).pop(role, None)
        recovered = self.intent.setdefault("recovered", [])
        if role not in recovered:
            recovered.append(role)

    def record_scale_attempt(self, role, version):
        self.attempts.append(role)
        self.intent.setdefault("attempts", {})[role] = version

    def clear_scale_attempt(self, role):
        self.intent.setdefault("attempts", {}).pop(role, None)

    def record_scaled_down(self, roles):
        self.intent["scaled_down"] = list(roles)
        self.scaled = list(roles)

    def read_intent(self):
        return self.intent

    def read_run_marker(self):
        return self.marker

    def verify_shutdown(self, identities):
        self.events.append("shutdown-proof")

    def invalidate_shutdown_marker(self, role):
        if role in self.fail_invalidation:
            raise OSError("marker invalidation failed")
        self.events.append(f"invalidate:{role}")

    def snapshot(self):
        self.events.append("snapshot")
        if self.fail_snapshot:
            raise RuntimeError("snapshot failed")

    def export(self, identities):
        self.events.append("export")

    def clear_intent(self):
        self.events.append("clear")
        self.intent = None

    def cleanup(self):
        self.events.append("cleanup")
        self.cleaned = True


def test_capture_restores_before_export_and_persists_before_stop():
    events = []
    controller.capture(API(events), Storage(events))
    assert events == ["preflight", "capacity", "intent",
                      "invalidate:master", "scale:0", "invalidate:worker", "scale:0", "stopped",
                      "shutdown-proof", "snapshot", "scale:1", "ready", "clear",
                      "export", "cleanup"]


def test_failed_marker_invalidation_leaves_no_scale_attempt():
    events = []
    api, storage = API(events), Storage(events)
    storage.fail_invalidation = {"master"}
    with pytest.raises(OSError, match="marker invalidation"):
        controller.capture(api, storage)
    assert storage.attempts == [], "a failed invalidation recorded a scale attempt"
    assert storage.intent is None

    # The next capture is not blocked by a stale attempt.
    storage.fail_invalidation = set()
    events.clear()
    controller.capture(api, storage)
    assert "export" in events


@pytest.mark.parametrize("failure", ["stop", "snapshot"])
def test_failure_always_restores_without_export(failure):
    events = []
    api, storage = API(events), Storage(events)
    api.fail_stop = failure == "stop"
    storage.fail_snapshot = failure == "snapshot"
    with pytest.raises(RuntimeError):
        controller.capture(api, storage)
    assert "scale:1" in events and "export" not in events
    assert storage.intent is None


def test_failed_recovery_keeps_durable_intent():
    events = []
    api, storage = API(events), Storage(events)
    api.fail_recovery = True
    with pytest.raises(RuntimeError):
        controller.capture(api, storage)
    assert storage.intent is not None
    assert "clear" not in events and "export" not in events


def test_conflicting_scale_down_is_not_recorded_for_restore():
    events = []
    api, storage = API(events), Storage(events)
    api.conflicts = {"worker"}
    with pytest.raises(controller.Conflict):
        controller.capture(api, storage)
    assert storage.scaled == ["master"]
    assert api.restored == ["master"], "recovery restored the operator-changed role"


def test_rescuer_recovers_existing_intent_without_capture():
    events = []
    storage = Storage(events)
    storage.intent = {"scaled_down": ["master", "worker"]}
    controller.recover(API(events), storage)
    assert events == ["scale:1", "ready", "clear"]


def test_rescuer_without_intent_makes_no_cluster_changes():
    events = []
    controller.recover(API(events), Storage(events))
    assert events == []


def ready_pod(uid, deletion_timestamp=None):
    metadata = {"uid": uid}
    if deletion_timestamp is not None:
        metadata["deletionTimestamp"] = deletion_timestamp
    return {"metadata": metadata,
            "status": {"conditions": [{"type": "Ready", "status": "True"}]}}


def test_recovery_waits_for_a_replacement_after_a_terminating_ready_pod(monkeypatch):
    import time
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    cluster = object.__new__(controller.Cluster)
    served = {"master": 0, "worker": 0}

    def request(path, replicas=None, resource_version=None):
        for role in controller.MANAGERS:
            if path == cluster.statefulset_path(role):
                return {"metadata": {"name": f"wazuh-manager-{role}",
                                     "resourceVersion": "rev-" + role},
                        "spec": {"replicas": 0}}
            if path == cluster.scale_path(role):
                return {} if replicas is not None else {"spec": {"replicas": 0}}
            if path == cluster.pod_path(role):
                served[role] += 1
                if served[role] == 1:
                    return ready_pod("old-" + role, "2026-01-01T00:00:00Z")
                return ready_pod("new-" + role)
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    storage = Storage([])
    storage.intent = {"scaled_down": ["master", "worker"]}
    cleared = []

    def clear_intent():
        cleared.append(dict(served))
        storage.intent = None

    storage.clear_intent = clear_intent
    controller.recover(cluster, storage)
    assert cleared == [{"master": 2, "worker": 2}], "intent cleared before a healthy replacement"
    assert clock[0] > 0, "wait did not continue past the terminating Ready pod"
    assert storage.intent is None


def delegation():
    return {"spec": {"syncPolicy": {"syncOptions": ["RespectIgnoreDifferences=true"]},
                     "ignoreDifferences": [
                         {"group": "apps", "kind": "StatefulSet", "namespace": "wazuh",
                          "name": f"wazuh-manager-{role}", "jsonPointers": ["/spec/replicas"]}
                         for role in ("master", "worker")]}}


def test_delegation_requires_current_application_policy():
    controller.check_delegation(delegation())
    for application in ({}, {"spec": {"ignoreDifferences": delegation()["spec"]["ignoreDifferences"]}}):
        with pytest.raises(ValueError):
            controller.check_delegation(application)


def test_delegation_requires_each_exact_manager():
    app = delegation()
    app["spec"]["ignoreDifferences"][0]["name"] = "*"
    with pytest.raises(ValueError):
        controller.check_delegation(app)


def binding(role):
    uid = controller.BINDINGS[role]
    pvc = f"wazuh-manager-{role}-wazuh-manager-{role}-0"
    return ({"metadata": {"uid": uid, "name": pvc},
             "spec": {"volumeName": "pvc-" + uid}, "status": {"phase": "Bound"}},
            {"metadata": {"name": "pvc-" + uid}, "status": {"phase": "Bound"},
             "spec": {"claimRef": {"uid": uid, "name": pvc, "namespace": "wazuh"},
                      "csi": {"driver": "nfs.csi.k8s.io", "volumeHandle": f"10.250.0.1#fast/k8s#pvc-{uid}##", "volumeAttributes": {"server": "10.250.0.1", "share": "/fast/k8s", "subdir": "pvc-" + uid}}}})


@pytest.mark.parametrize("changed", ["uid", "server", "share", "phase", "volume_phase"])
def test_binding_change_fails_closed(changed):
    claim, volume = binding("master")
    controller.check_binding("master", claim, volume)
    if changed == "uid":
        volume["spec"]["claimRef"]["uid"] = "replacement"
    elif changed == "phase":
        claim["status"]["phase"] = "Lost"
    elif changed == "volume_phase":
        volume["status"]["phase"] = "Released"
    else:
        volume["spec"]["csi"]["volumeAttributes"][changed] = "unexpected"
    with pytest.raises(ValueError):
        controller.check_binding("master", claim, volume)


def test_recovery_attempts_both_managers_even_if_first_api_fails():
    cluster = object.__new__(controller.Cluster)
    calls = []
    def request(path, replicas, resource_version=None):
        calls.append((path, replicas))
        if "master" in path:
            raise RuntimeError("API unavailable")
    cluster.request = request
    with pytest.raises(RuntimeError):
        cluster.scale(1)
    assert len(calls) == 2 and all(replicas == 1 for _, replicas in calls)


def statefulset(role, policy=None, replicas=1):
    spec = {"replicas": replicas}
    if policy is not None:
        spec["persistentVolumeClaimRetentionPolicy"] = policy
    return {"metadata": {"name": f"wazuh-manager-{role}", "resourceVersion": "rev-" + role},
            "spec": spec, "status": {"replicas": replicas}}


def test_retention_accepts_default_and_retained_claims():
    for policy in (None, {"whenScaled": "Retain"}, {"whenDeleted": "Delete"},
                   {"whenScaled": "Retain", "whenDeleted": "Delete"}):
        assert controller.check_retention("master", statefulset("master", policy)) == "rev-master"


@pytest.mark.parametrize("policy", [{"whenScaled": "Delete"}, "Retain", []])
def test_retention_fails_closed_on_deleting_or_malformed_policy(policy):
    with pytest.raises(ValueError, match="retention"):
        controller.check_retention("master", statefulset("master", policy))


@pytest.mark.parametrize("statefulset_object", [
    {"metadata": {"name": "wazuh-manager-master"}, "spec": {}},
    statefulset("worker"),
    None,
])
def test_retention_fails_closed_without_a_verified_object(statefulset_object):
    with pytest.raises(ValueError, match="retention"):
        controller.check_retention("master", statefulset_object or {})


def scale_cluster():
    cluster = object.__new__(controller.Cluster)
    patches = []

    def request(path, replicas=None, resource_version=None):
        patches.append((path, replicas, resource_version))
        return {}

    cluster.request = request
    return cluster, patches


def test_scale_down_pins_each_validated_statefulset_version():
    cluster, patches = scale_cluster()
    versions = {"master": "rev-master", "worker": "rev-worker"}
    cluster.scale(0, versions=versions)
    assert patches == [(cluster.scale_path(role), 0, versions[role])
                       for role in controller.MANAGERS]


def test_scale_down_conflict_aborts_before_the_second_patch():
    cluster, patches = scale_cluster()
    request = cluster.request
    attempts = []

    def conflict(path, replicas=None, resource_version=None):
        attempts.append(path)
        if path == cluster.scale_path("master"):
            raise controller.Conflict("operator changed the replica count")
        return request(path, replicas, resource_version)

    cluster.request = conflict
    with pytest.raises(controller.Conflict):
        cluster.scale(0, versions={"master": "rev-master", "worker": "rev-worker"})
    assert [path for path in attempts if path.endswith("/scale")] == [cluster.scale_path("master")]
    assert patches == []


def test_recovery_restores_only_roles_recorded_as_scaled_down():
    events = []
    api, storage = API(events), Storage(events)
    storage.intent = {"scaled_down": ["worker"]}
    controller.recover(api, storage)
    assert api.restored == ["worker"], "recovery touched a role outside the intent"
    assert events == ["scale:1", "ready", "clear"]


def test_restore_skips_a_role_the_operator_scaled_away():
    cluster = object.__new__(controller.Cluster)
    patches = []

    def request(path, replicas=None, resource_version=None):
        if path == cluster.statefulset_path("master"):
            return {"metadata": {"name": "wazuh-manager-master", "resourceVersion": "rev"},
                    "spec": {"replicas": 2}}
        if path == cluster.scale_path("master"):
            patches.append((replicas, resource_version))
            return {}
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    assert cluster.restore(("master",), {}, {}) == (["master"], [], [])
    assert patches == [], "recovery overwrote the operator's replica change"


def test_restore_conflict_does_not_overwrite_a_newer_change():
    cluster = object.__new__(controller.Cluster)

    def request(path, replicas=None, resource_version=None):
        if path == cluster.statefulset_path("master"):
            return {"metadata": {"name": "wazuh-manager-master", "resourceVersion": "rev"},
                    "spec": {"replicas": 0}}
        if path == cluster.scale_path("master"):
            raise controller.Conflict("operator changed the object")
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    assert cluster.restore(("master",), {}, {}) == ([], [], ["master"])


def test_restore_conflict_keeps_the_intent():
    events = []
    api, storage = API(events), Storage(events)
    storage.intent = {"scaled_down": ["master"]}
    api.restore_conflicts = {"master"}
    with pytest.raises(RuntimeError, match="recovery incomplete"):
        controller.recover(api, storage)
    assert storage.intent is not None


def test_partial_recovery_does_not_restore_an_operator_stopped_role():
    events = []
    api, storage = API(events), Storage(events)
    storage.intent = {"scaled_down": ["master", "worker"]}
    api.restore_conflicts = {"worker"}
    with pytest.raises(RuntimeError, match="recovery incomplete"):
        controller.recover(api, storage)
    assert storage.intent["scaled_down"] == ["worker"]
    assert storage.intent["recovered"] == ["master"]
    # The operator now stops the already recovered master; rescue must leave it.
    api.restore_conflicts = set()
    api.restored.clear()
    controller.recover(api, storage)
    assert api.restored == ["worker"], "recovery restored an operator-stopped recovered role"
    assert storage.intent is None


def test_partial_readiness_persists_each_ready_role(monkeypatch):
    cluster = object.__new__(controller.Cluster)
    patches = []
    fail = {"worker": True}

    def request(path, replicas=None, resource_version=None):
        for role in controller.MANAGERS:
            if path == cluster.statefulset_path(role):
                return {"metadata": {"name": f"wazuh-manager-{role}",
                                     "uid": "sts-" + role,
                                     "resourceVersion": "rev-" + role},
                        "spec": {"replicas": 0}}
            if path == cluster.scale_path(role):
                patches.append((role, replicas))
                return {}
            if path == cluster.pod_path(role):
                if role == "worker" and fail["worker"]:
                    raise RuntimeError("worker Pod GET failed")
                return {"metadata": {"uid": "uid-" + role},
                        "status": {"conditions": [{"type": "Ready", "status": "True"}]}}
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    storage = Storage([])
    storage.intent = {"scaled_down": ["master", "worker"]}
    with pytest.raises(RuntimeError, match="readiness"):
        controller.recover(cluster, storage)
    assert storage.intent["scaled_down"] == ["worker"]
    assert storage.intent["recovered"] == ["master"], \
        "a Ready role was not persisted before the next Pod GET failed"

    # The operator stops the already recovered master; only worker is restored.
    fail["worker"] = False
    patches.clear()
    controller.recover(cluster, storage)
    assert ("master", 1) not in patches
    assert ("worker", 1) in patches
    assert storage.intent is None


def test_restore_refuses_a_recreated_statefulset():
    cluster = object.__new__(controller.Cluster)
    patches = []

    def request(path, replicas=None, resource_version=None):
        if path == cluster.statefulset_path("master"):
            return {"metadata": {"name": "wazuh-manager-master",
                                 "uid": "replacement-uid",
                                 "resourceVersion": "rev"},
                    "spec": {"replicas": 0}}
        if path == cluster.scale_path("master"):
            patches.append((replicas, resource_version))
            return {}
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    assert cluster.restore(("master",), {}, {"master": "original-uid"}) == ([], ["master"], [])
    assert patches == [], "recovery scaled a recreated StatefulSet"


def restore_cluster(count, version, bump=True, after_count=None):
    cluster = object.__new__(controller.Cluster)
    patches = []
    state = {"version": version, "count": count}

    def request(path, replicas=None, resource_version=None):
        for role in controller.MANAGERS:
            if path == cluster.statefulset_path(role):
                return {"metadata": {"name": f"wazuh-manager-{role}",
                                     "resourceVersion": state["version"]},
                        "spec": {"replicas": state["count"]}}
            if path == cluster.scale_path(role):
                patches.append((role, replicas, resource_version))
                if bump and replicas is not None:
                    state["version"] = version + "-bumped"
                    state["count"] = count if after_count is None else after_count
                return {}
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    return cluster, patches


def test_recovery_fences_an_outstanding_scale_down():
    # The object still carries the attempted version, so the delayed PATCH
    # could commit; a conditional write to one invalidates that precondition.
    cluster, patches = restore_cluster(1, "rev")
    assert cluster.restore((), {"master": "rev"}, {}) == (["master"], [], [])
    assert patches == [("master", 1, "rev")]


def test_recovery_retains_intent_when_the_fence_patch_is_a_no_op():
    # A 1->1 patch that does not bump the version leaves the delayed PATCH
    # matching, so recovery must not clear the intent.
    cluster, patches = restore_cluster(1, "rev", bump=False)
    assert cluster.restore((), {"master": "rev"}, {}) == ([], ["master"], [])
    assert patches == [("master", 1, "rev")]


def test_recovery_retains_intent_when_the_fenced_stop_lands_on_zero():
    # The delayed scale-down committed between the PATCH and the re-read: a new
    # version with zero desired replicas is still not a recovered manager.
    cluster, patches = restore_cluster(1, "rev", after_count=0)
    assert cluster.restore((), {"master": "rev"}, {}) == ([], ["master"], [])
    assert patches == [("master", 1, "rev")]
    storage = Storage([])
    storage.intent = {"attempts": {"master": "rev"}}
    with pytest.raises(RuntimeError, match="explicit reconciliation"):
        controller.recover(cluster, storage)
    assert storage.intent is not None


def test_recovery_allows_a_scale_down_whose_precondition_can_no_longer_match():
    cluster, patches = restore_cluster(1, "operator-version")
    assert cluster.restore((), {"master": "rev"}, {}) == (["master"], [], [])
    assert patches == [], "a stale scale-down PATCH would conflict already"


def test_recovery_leaves_an_unattributed_zero_for_reconciliation():
    cluster, patches = restore_cluster(0, "operator-version")
    assert cluster.restore((), {"master": "rev"}, {}) == ([], ["master"], [])
    assert patches == [], "an ambiguous zero must not be scaled back automatically"


def test_restore_requires_readiness_without_changing_an_operator_raised_count():
    cluster, patches = restore_cluster(2, "operator-version")
    assert cluster.restore(("master",), {}, {}) == (["master"], [], [])
    assert patches == [], "recovery changed an operator's replica count"


def test_recovery_retains_intent_when_an_operator_raised_pod_is_unready(monkeypatch):
    import time
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    cluster = object.__new__(controller.Cluster)

    def request(path, replicas=None, resource_version=None):
        for role in controller.MANAGERS:
            if path == cluster.statefulset_path(role):
                return {"metadata": {"name": f"wazuh-manager-{role}",
                                     "resourceVersion": "rev-" + role},
                        "spec": {"replicas": 2}}
            if path == cluster.pod_path(role):
                return {"metadata": {"uid": "uid-" + role},
                        "status": {"conditions": []}}
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    storage = Storage([])
    storage.intent = {"scaled_down": ["master"]}
    with pytest.raises(RuntimeError, match="readiness"):
        controller.recover(cluster, storage)
    assert storage.intent is not None, "intent cleared while the named Pod was unready"


def test_unattributed_zero_retains_intent_for_reconciliation():
    events = []
    api, storage = API(events), Storage(events)
    storage.intent = {"attempts": {"master": "rev"}}
    api.unresolved = {"master"}
    with pytest.raises(RuntimeError, match="explicit reconciliation"):
        controller.recover(api, storage)
    assert storage.intent is not None
    assert "clear" not in events


def test_recovery_attempts_each_recorded_role_independently():
    cluster = object.__new__(controller.Cluster)
    patches = []

    def request(path, replicas=None, resource_version=None):
        for role in controller.MANAGERS:
            if path == cluster.statefulset_path(role):
                if role == "master":
                    raise RuntimeError("API unavailable")
                return {"metadata": {"name": "wazuh-manager-worker",
                                     "resourceVersion": "rev-worker"},
                        "spec": {"replicas": 0}}
            if path == cluster.scale_path(role):
                patches.append((role, replicas, resource_version))
                return {}
        raise AssertionError("unexpected API request " + path)

    cluster.request = request
    assert cluster.restore(("master", "worker"), {}, {}) == (["worker"], [], ["master"])
    assert patches == [("worker", 1, "rev-worker")]


def test_recovery_rechecks_readiness_before_clearing_intent():
    cluster = object.__new__(controller.Cluster)

    def request(path, replicas=None, resource_version=None):
        for role in controller.MANAGERS:
            if path == cluster.statefulset_path(role):
                return {"metadata": {"name": f"wazuh-manager-{role}",
                                     "resourceVersion": "rev-" + role},
                        "spec": {"replicas": 1}}
            if path == cluster.pod_path(role):
                return {"metadata": {"uid": "uid-" + role},
                        "status": {"conditions": []}}
        raise AssertionError("restore PATCHed an already restored role")

    cluster.request = request
    attempts = []

    def wait_ready(roles=controller.MANAGERS):
        attempts.append(tuple(roles))
        if len(attempts) == 1:
            raise TimeoutError("readiness")

    cluster.wait_ready = wait_ready
    storage = Storage([])
    storage.intent = {"scaled_down": ["master", "worker"]}
    with pytest.raises(RuntimeError, match="readiness"):
        controller.recover(cluster, storage)
    assert storage.intent is not None, "intent cleared before readiness passed"
    controller.recover(cluster, storage)
    assert attempts == [("master", "worker"), ("master", "worker")]
    assert storage.intent is None


def test_scale_up_does_not_pin_a_version():
    cluster, patches = scale_cluster()
    cluster.scale(1)
    assert patches == [(cluster.scale_path(role), 1, None) for role in controller.MANAGERS]


def test_capture_waits_for_archive_staging_cleanup(tmp_path, monkeypatch):
    import fcntl
    import threading
    import time
    lock_path = tmp_path / "capture.lock"
    held = threading.Event()
    release = threading.Event()

    def holder():
        with lock_path.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held.set()
            release.wait(5)

    thread = threading.Thread(target=holder)
    thread.start()
    assert held.wait(2)
    monkeypatch.setattr(controller, "BUNDLE_LOCK_POLL_SECONDS", 0.02)
    try:
        with lock_path.open("a") as handle:
            threading.Timer(0.2, release.set).start()
            started = time.monotonic()
            controller.lock_with_wait(handle, seconds=2)
            assert time.monotonic() - started < 2, \
                "capture gave up on a short staging-cleanup wait"
    finally:
        release.set()
        thread.join()


def test_request_deadline_aborts_a_trickling_response(monkeypatch, tmp_path):
    import http.server
    import threading
    import time

    stop = threading.Event()

    class Trickle(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "10000")
            self.end_headers()
            self.wfile.write(b"{")
            self.wfile.flush()
            while not stop.wait(0.1):
                try:
                    self.wfile.write(b" ")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Trickle)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        cluster = object.__new__(controller.Cluster)
        cluster.endpoint = f"http://127.0.0.1:{server.server_address[1]}"
        cluster.context = None
        cluster.token_file = tmp_path / "token"
        cluster.token_file.write_text("token")
        monkeypatch.setattr(controller, "API_REQUEST_TIMEOUT_SECONDS", 0.5)
        started = time.monotonic()
        with pytest.raises(TimeoutError, match="deadline"):
            cluster.request("/api/v1/namespaces/wazuh/pods/wazuh-manager-master-0")
        assert time.monotonic() - started < 3, "trickling body outlived the deadline"
    finally:
        stop.set()
        server.shutdown()
        server.server_close()


def local_cluster(server, tmp_path):
    cluster = object.__new__(controller.Cluster)
    cluster.endpoint = f"http://127.0.0.1:{server.server_address[1]}"
    cluster.context = None
    cluster.token_file = tmp_path / "token"
    cluster.token_file.write_text("token")
    return cluster


def test_request_deadline_bounds_a_trickling_header(monkeypatch, tmp_path):
    import http.server
    import threading
    import time

    stop = threading.Event()
    calls = []
    slow = controller.Cluster.pod_path("master")

    class TrickleHeader(http.server.BaseHTTPRequestHandler):
        def respond(self):
            length = int(self.headers.get("Content-Length", 0))
            if length:
                self.rfile.read(length)
            calls.append(f"{self.command} {self.path}")
            if self.path == slow:
                # A complete status line, then header bytes one at a time with no
                # terminating blank line: urllib's socket timeout never fires.
                self.wfile.write(b"HTTP/1.1 200 OK\r\n")
                self.wfile.flush()
                while not stop.is_set():
                    for byte in b"X-Slow: a\r\n":
                        if stop.wait(0.02):
                            return
                        try:
                            self.wfile.write(bytes((byte,)))
                            self.wfile.flush()
                        except OSError:
                            return
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        do_GET = do_PATCH = respond

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TrickleHeader)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        cluster = local_cluster(server, tmp_path)
        monkeypatch.setattr(controller, "API_REQUEST_TIMEOUT_SECONDS", 0.5)
        started = time.monotonic()
        with pytest.raises(TimeoutError, match="deadline"):
            cluster.request(slow)
        elapsed = time.monotonic() - started
        assert 0.4 <= elapsed < 3, f"trickling header outlived the deadline ({elapsed:.2f} s)"
        cluster.scale(1)
        assert calls[-2:] == [f"PATCH {controller.Cluster.scale_path(role)}"
                              for role in controller.MANAGERS]
    finally:
        stop.set()
        server.shutdown()
        server.server_close()


def test_request_deadline_bounds_a_trickling_tls_handshake(monkeypatch, tmp_path):
    import socket
    import ssl
    import threading
    import time

    stop = threading.Event()
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def serve():
        conn, _ = listener.accept()
        with conn:
            try:
                conn.recv(4096)
                # A valid 16 KiB TLS handshake record, then one body byte at a
                # time. The handshake must be cut at the request deadline.
                conn.sendall(b"\x16\x03\x03\x40\x00")
                while not stop.wait(0.02):
                    conn.sendall(b" ")
            except OSError:
                pass

    threading.Thread(target=serve, daemon=True).start()
    real_connect = socket.create_connection

    def delayed_connect(address, timeout=None):
        # Spend 0.4 s of the 0.5 s budget before the handshake. A fresh
        # handshake timeout would then end near 0.9 s, not at the deadline.
        sock = real_connect(address, timeout=timeout)
        time.sleep(0.4)
        return sock

    monkeypatch.setattr(socket, "create_connection", delayed_connect)
    try:
        cluster = object.__new__(controller.Cluster)
        cluster.endpoint = f"https://127.0.0.1:{listener.getsockname()[1]}"
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        cluster.context = context
        cluster.token_file = tmp_path / "token"
        cluster.token_file.write_text("token")
        monkeypatch.setattr(controller, "API_REQUEST_TIMEOUT_SECONDS", 0.5)
        started = time.monotonic()
        with pytest.raises(TimeoutError, match="deadline"):
            cluster.request(controller.Cluster.pod_path("master"))
        elapsed = time.monotonic() - started
        assert 0.4 <= elapsed < 0.8, f"handshake did not share the deadline ({elapsed:.2f} s)"
    finally:
        stop.set()
        listener.close()


def test_request_returns_parsed_json_within_the_deadline(tmp_path):
    import http.server
    import threading

    class Normal(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"spec": {"replicas": 1}}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Normal)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        cluster = local_cluster(server, tmp_path)
        assert cluster.request(controller.Cluster.scale_path("master")) == {"spec": {"replicas": 1}}
    finally:
        server.shutdown()
        server.server_close()


def test_request_maps_a_stale_resource_version_to_conflict(tmp_path):
    import http.server
    import threading

    class Stale(http.server.BaseHTTPRequestHandler):
        def do_PATCH(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(409)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stale)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        cluster = local_cluster(server, tmp_path)
        with pytest.raises(controller.Conflict):
            cluster.request(controller.Cluster.scale_path("master"), 0, "rev-master")
    finally:
        server.shutdown()
        server.server_close()


def test_atomic_state_is_private_and_replaces_complete_json(tmp_path):
    import json
    import stat
    path = tmp_path / "intent.json"
    controller.atomic_json(path, {"generation": 1})
    controller.atomic_json(path, {"generation": 2})
    assert json.loads(path.read_text()) == {"generation": 2}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert list(tmp_path.iterdir()) == [path]


def test_cleanup_rejects_unowned_snapshot_before_any_command(tmp_path, monkeypatch):
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path, tmp_path)
    (tmp_path / "snapshot.json").write_text(json.dumps({"name": "fast-pool/data@unrelated"}))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("must not call zfs"))
    with pytest.raises(ValueError):
        storage.cleanup()


def test_capture_refuses_outstanding_recovery_intent():
    events = []
    storage = Storage(events)
    storage.intent = {"pending": True}
    with pytest.raises(RuntimeError):
        controller.capture(API(events), storage)
    assert events == []


@pytest.mark.parametrize("change", [{"pod_uid": "old"}, {"stopped_at": 99},
                                     {"stopped_at": 111}, {"stopped_at": True},
                                     {"wazuh_databases_gracefully_stopped": False}])
def test_shutdown_marker_rejects_stale_failed_or_wrong_pod(change):
    proof = {"schema": 1, "pod_uid": "current", "stopped_at": 105,
             "wazuh_databases_gracefully_stopped": True}
    controller.check_shutdown(proof, "current", 100, 110)
    proof.update(change)
    with pytest.raises(ValueError):
        controller.check_shutdown(proof, "current", 100, 110)


def manager_marker(tmp_path, monkeypatch, role="master"):
    monkeypatch.setattr(controller, "FAST_ROOT", str(tmp_path))
    path = Path(controller.shutdown_marker_path(role))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_shutdown_marker_rejects_a_fifo_without_blocking(tmp_path, monkeypatch):
    import os
    marker = manager_marker(tmp_path, monkeypatch)
    os.mkfifo(marker)
    with pytest.raises(ValueError, match="bounded regular file"):
        controller.read_shutdown_marker("master")


def test_shutdown_marker_does_not_follow_a_final_symlink(tmp_path, monkeypatch):
    marker = manager_marker(tmp_path, monkeypatch)
    target = tmp_path / "target"
    target.write_text('{"schema": 1}')
    marker.symlink_to(target)
    with pytest.raises(OSError):
        controller.read_shutdown_marker("master")


def test_shutdown_marker_rejects_oversized_input_before_json(tmp_path, monkeypatch):
    marker = manager_marker(tmp_path, monkeypatch)
    marker.write_bytes(b" " * controller.SHUTDOWN_MARKER_MAX_BYTES + b'{"schema": 1}')
    with pytest.raises(ValueError, match="bounded regular file"):
        controller.read_shutdown_marker("master")


def test_shutdown_marker_reads_a_bounded_regular_proof(tmp_path, monkeypatch):
    marker = manager_marker(tmp_path, monkeypatch)
    marker.write_text('{"schema": 1}')
    assert controller.read_shutdown_marker("master") == {"schema": 1}


def test_symlinked_queue_directory_cannot_redirect_marker_unlink(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(controller, "FAST_ROOT", str(tmp_path))
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / controller.MARKER_NAME
    marker.write_text(json.dumps({"schema": 1}))
    (tmp_path / "k8s").symlink_to(outside)
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    with pytest.raises(OSError):
        storage.invalidate_shutdown_marker("master")
    assert marker.exists(), "a symlinked queue component redirected the unlink"
    with pytest.raises(OSError):
        storage.verify_shutdown({"master": "uid-master"})


def test_previous_shutdown_marker_cannot_authorize_a_snapshot(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(controller, "FAST_ROOT", str(tmp_path))
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.started = 100
    for role in controller.MANAGERS:
        path = Path(controller.shutdown_marker_path(role))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"schema": 1, "pod_uid": "uid-" + role,
                                    "stopped_at": 105,
                                    "wazuh_databases_gracefully_stopped": True}))
    storage.invalidate_shutdown_marker("master")
    with pytest.raises(OSError):
        storage.verify_shutdown({"master": "uid-master", "worker": "uid-worker"})
    # A fresh proof written for this scale-down still authorizes the snapshot.
    Path(controller.shutdown_marker_path("master")).write_text(json.dumps({
        "schema": 1, "pod_uid": "uid-master", "stopped_at": 106,
        "wazuh_databases_gracefully_stopped": True}))
    storage.verify_shutdown({"master": "uid-master", "worker": "uid-worker"})


def test_enrollment_reads_are_bounded_and_do_not_follow_or_block(tmp_path):
    import os
    path = tmp_path / "client.keys"
    path.write_text("key\n")
    assert controller.read_bounded_file(path, 1024) == b"key\n"
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    with pytest.raises(ValueError, match="Unsafe bounded file"):
        controller.read_bounded_file(fifo, 1024)
    oversized = tmp_path / "oversized"
    oversized.write_bytes(b"x" * 11)
    with pytest.raises(ValueError, match="Unsafe bounded file"):
        controller.read_bounded_file(oversized, 10)
    link = tmp_path / "link"
    link.symlink_to(path)
    with pytest.raises(OSError):
        controller.read_bounded_file(link, 1024)


class Transport:
    def __init__(self, events, fail=None):
        self.events, self.fail = events, fail

    def select_index_capture(self):
        self.events.append("index-preflight")
        if self.fail == "preflight":
            raise ValueError("no fresh native snapshot")
        return {"index_capture": "/fixture/native"}

    def assemble(self, manager, index):
        self.events.append("encrypted-publication")
        assert str(manager) == "/fixture/output/managers/wazuh-fixture"
        assert index == "/fixture/native"
        if self.fail == "publish":
            raise ValueError("encrypted readback failed")
        return {"source_started": 123}


def pipeline_storage(events):
    storage = Storage(events)
    storage.output = Path("/fixture/output")
    storage.capture_id = "wazuh-fixture"
    return storage


def test_native_preflight_failure_prevents_any_quiesce():
    events = []
    with pytest.raises(ValueError):
        controller.pipeline(API(events), pipeline_storage(events), Transport(events, "preflight"))
    assert events == ["retry-pending", "index-preflight"]


def test_pending_delivery_is_retried_before_the_next_quiesce():
    events = []
    storage = pipeline_storage(events)
    receipt = controller.pipeline(API(events), storage, Transport(events))
    assert events[:2] == ["retry-pending", "index-preflight"], \
        "pending delivery did not run before index selection and quiesce"
    assert receipt == {"source_started": 123}


def test_encryption_follows_recovery_and_export():
    events = []
    receipt = controller.pipeline(API(events), pipeline_storage(events), Transport(events))
    assert events[0] == "retry-pending"
    assert events[1] == "index-preflight"
    assert events[-3:] == ["export", "cleanup", "encrypted-publication"]
    assert receipt == {"source_started": 123}


def test_snapshot_is_reclaimed_before_delivery_begins():
    events = []
    storage = pipeline_storage(events)
    seen = []

    class Stalled(Transport):
        def assemble(self, manager, index):
            seen.append(storage.cleaned)
            return {"source_started": 123}

    controller.pipeline(API(events), storage, Stalled(events))
    assert seen == [True], "delivery started while the snapshot still held fast-pool blocks"


def test_publication_failure_is_failure_after_managers_recover():
    events = []
    storage = pipeline_storage(events)
    with pytest.raises(ValueError):
        controller.pipeline(API(events), storage, Transport(events, "publish"))
    assert storage.intent is None and "ready" in events


@pytest.mark.parametrize("published", [False, True])
def test_export_failure_keeps_the_pair_only_after_publication(published):
    events = []
    storage = pipeline_storage(events)
    storage.published = published

    def export(identities):
        events.append("export")
        raise RuntimeError("export failed")

    storage.export = export
    with pytest.raises(RuntimeError, match="export failed"):
        controller.pipeline(API(events), storage, Transport(events))
    assert storage.abandoned is (not published), \
        "an already published archive was dropped from delivery retry"


def test_successful_pending_retry_publishes_freshness_without_a_new_capture():
    events = []
    storage = pipeline_storage(events)
    storage.retry_receipts = [{"source_started": 7}]
    published = []
    with pytest.raises(ValueError, match="no fresh native snapshot"):
        controller.pipeline(API(events), storage, Transport(events, "preflight"),
                            published.append)
    assert published == [{"source_started": 7}], \
        "a successful retry did not update freshness before index selection"


def test_undelivered_pair_is_retried_after_transport_recovers(tmp_path):
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    (tmp_path / "output" / "managers" / "wazuh-old").mkdir(parents=True)
    record = {"capture_id": "wazuh-old", "index_capture": "/fixture/index"}
    storage.write_pending([record])

    class Transport:
        def __init__(self):
            self.fail = True
            self.calls = []

        def assemble(self, directory, index):
            self.calls.append((str(directory), index))
            if self.fail:
                raise ValueError("transport down")
            return {"source_started": 1}

    transport = Transport()
    with pytest.raises(ValueError, match="transport down"):
        storage.retry_pending(transport)
    assert storage.read_pending() == [record], "a failed delivery lost its persisted pair"

    transport.fail = False
    receipts = []
    storage.retry_pending(transport, receipts.append)
    assert transport.calls[-1] == (str(tmp_path / "output" / "managers" / "wazuh-old"),
                                   "/fixture/index")
    assert receipts == [{"source_started": 1}]
    assert storage.read_pending() == [], "a recovered delivery left its pair queued"


def pending_storage(tmp_path, names):
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    records = []
    for name in names:
        (tmp_path / "output" / "managers" / name).mkdir(parents=True)
        records.append({"capture_id": name, "index_capture": "/fixture/" + name})
    storage.write_pending(records)
    return storage, records


class PendingTransport:
    def __init__(self, fail_on=None):
        self.fail_on = fail_on

    def assemble(self, directory, index):
        if self.fail_on is not None and index.endswith(self.fail_on):
            raise ValueError("transport down")
        return {"source_started": 1, "index": index}


def test_pending_receipt_is_published_before_its_record_is_removed(tmp_path):
    storage, records = pending_storage(tmp_path, ["wazuh-a"])
    seen = []

    def freshness(receipt):
        seen.append((receipt, storage.read_pending()))

    storage.retry_pending(PendingTransport(), freshness)
    assert seen == [({"source_started": 1, "index": "/fixture/wazuh-a"}, records)], \
        "the record was removed before its receipt was persisted"
    assert storage.read_pending() == []


def test_pending_batch_keeps_later_records_after_an_earlier_success(tmp_path):
    storage, records = pending_storage(tmp_path, ["wazuh-a", "wazuh-b"])
    published = []
    with pytest.raises(ValueError, match="transport down"):
        storage.retry_pending(PendingTransport(fail_on="wazuh-b"), published.append)
    assert published == [{"source_started": 1, "index": "/fixture/wazuh-a"}]
    assert storage.read_pending() == [records[1]]


def test_pending_record_survives_a_freshness_write_failure(tmp_path):
    storage, records = pending_storage(tmp_path, ["wazuh-a"])

    def freshness(receipt):
        raise RuntimeError("textfile unavailable")

    with pytest.raises(RuntimeError, match="textfile unavailable"):
        storage.retry_pending(PendingTransport(), freshness)
    assert storage.read_pending() == records, "an acknowledged pair lost its only record"


def test_first_delivery_keeps_the_pair_when_freshness_fails(tmp_path):
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    (tmp_path / "output" / "managers" / storage.capture_id).mkdir(parents=True)
    record = {"capture_id": storage.capture_id, "index_capture": "/fixture/index"}
    storage.write_pending([record])

    class Transport:
        def assemble(self, directory, index):
            return {"source_started": 1}

    def freshness(receipt):
        raise RuntimeError("textfile unavailable")

    with pytest.raises(RuntimeError, match="textfile unavailable"):
        storage.deliver_current(Transport(), freshness)
    assert storage.read_pending() == [record], "first delivery lost its pair on a freshness failure"
    assert storage.deliver_current(Transport(), lambda receipt: None) == {"source_started": 1}
    assert storage.read_pending() == []


def test_retired_archive_reconciles_the_transport_receipt(tmp_path, monkeypatch):
    import json
    proof = tmp_path / "proof"
    proof.mkdir()
    monkeypatch.setattr(controller, "PROOF_ROOT", str(proof))
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    index = "/bulk/k8s/pvc-4c197eed/recovery-captures/wazuh-20260101t000000z-abcdef12"
    record = {"capture_id": "wazuh-" + "a" * 32, "index_capture": index}
    storage.write_pending([record])
    receipt = {"snapshot_id": "f" * 64, "source_started": 123}
    (proof / "wazuh-20260101t000000z-abcdef12.json").write_text(json.dumps(receipt))

    class Transport:
        def assemble(self, directory, index):
            pytest.fail("must not assemble an already retired pair")

    published = []
    storage.retry_pending(Transport(), published.append)
    assert published == [receipt], "a retired delivered pair lost its freshness"
    assert storage.read_pending() == []


def test_missing_archive_without_a_receipt_is_dropped(tmp_path, monkeypatch):
    proof = tmp_path / "proof"
    proof.mkdir()
    monkeypatch.setattr(controller, "PROOF_ROOT", str(proof))
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    record = {"capture_id": "wazuh-" + "b" * 32,
              "index_capture": "/bulk/k8s/index-captures/wazuh-20260101t000000z-abcdef12"}
    storage.write_pending([record])

    class Transport:
        def assemble(self, directory, index):
            pytest.fail("must not assemble a pair that never exported")

    published = []
    storage.retry_pending(Transport(), published.append)
    assert published == []
    assert storage.read_pending() == []


def test_unreadable_proof_directory_keeps_the_pair_until_repaired(tmp_path, monkeypatch):
    import json
    blocker = tmp_path / "blocked"
    blocker.write_text("")
    monkeypatch.setattr(controller, "PROOF_ROOT", str(blocker / "proof"))
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    index = "/bulk/k8s/index-captures/wazuh-20260101t000000z-abcdef12"
    record = {"capture_id": "wazuh-" + "e" * 32, "index_capture": index}
    storage.write_pending([record])
    published = []
    with pytest.raises(NotADirectoryError):
        storage.retry_pending(PendingTransport(), published.append)
    assert storage.read_pending() == [record], "an unreadable proof path dropped the pair"
    blocker.unlink()
    blocker.mkdir()
    (blocker / "proof").mkdir()
    receipt = {"snapshot_id": "f" * 64, "source_started": 9}
    (blocker / "proof" / "wazuh-20260101t000000z-abcdef12.json").write_text(json.dumps(receipt))
    storage.retry_pending(PendingTransport(), published.append)
    assert published == [receipt]
    assert storage.read_pending() == []


def test_invalid_receipt_keeps_the_pair_until_repaired(tmp_path, monkeypatch):
    import json
    proof = tmp_path / "proof"
    proof.mkdir()
    monkeypatch.setattr(controller, "PROOF_ROOT", str(proof))
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    index = "/bulk/k8s/index-captures/wazuh-20260101t000000z-abcdef12"
    record = {"capture_id": "wazuh-" + "d" * 32, "index_capture": index}
    storage.write_pending([record])
    receipt_path = proof / "wazuh-20260101t000000z-abcdef12.json"
    receipt_path.write_text("{not-json")
    published = []
    with pytest.raises(ValueError, match="Invalid transport receipt"):
        storage.retry_pending(PendingTransport(), published.append)
    assert storage.read_pending() == [record], "an invalid receipt dropped the pair"
    assert published == []
    receipt = {"snapshot_id": "f" * 64, "source_started": 7}
    receipt_path.write_text(json.dumps(receipt))
    storage.retry_pending(PendingTransport(), published.append)
    assert published == [receipt]
    assert storage.read_pending() == []


def test_transient_receipt_lookup_error_keeps_the_pair_queued(tmp_path, monkeypatch):
    import errno
    import json
    import os as os_module
    proof = tmp_path / "proof"
    proof.mkdir()
    monkeypatch.setattr(controller, "PROOF_ROOT", str(proof))
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    index = "/bulk/k8s/index-captures/wazuh-20260101t000000z-abcdef12"
    record = {"capture_id": "wazuh-" + "c" * 32, "index_capture": index}
    storage.write_pending([record])
    receipt = {"snapshot_id": "f" * 64, "source_started": 123}
    (proof / "wazuh-20260101t000000z-abcdef12.json").write_text(json.dumps(receipt))
    real_open = os_module.open
    lookups = [0]

    def flaky_open(path, *args, **kwargs):
        if str(path).startswith(str(proof)) and lookups[0] == 0:
            lookups[0] += 1
            raise OSError(errno.EIO, "transient lookup error")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os_module, "open", flaky_open)
    published = []
    with pytest.raises(OSError, match="transient"):
        storage.retry_pending(PendingTransport(), published.append)
    assert storage.read_pending() == [record], "a transient lookup error dropped the pair"
    assert published == []
    storage.retry_pending(PendingTransport(), published.append)
    assert published == [receipt]
    assert storage.read_pending() == []


@pytest.fixture
def private_transport(tmp_path, monkeypatch):
    import os
    # Preserve real file descriptors/modes; emulate the production root ownership.
    original = os.fstat
    def root_stat(fd):
        fields = list(original(fd)); fields[4] = 0
        return os.stat_result(fields)
    monkeypatch.setattr(os, "fstat", root_stat)
    transport = tmp_path / "transport"
    transport.mkdir(mode=0o700)
    release = transport / ("a" * 40)
    release.mkdir(mode=0o700)
    path = release / "wazuh-backup.py"
    path.write_text("VALUE = 42\n")
    path.chmod(0o500); release.chmod(0o500)
    return path


def test_only_exact_reviewed_private_transport_bytes_execute(private_transport):
    import hashlib
    digest = hashlib.sha256(private_transport.read_bytes()).hexdigest()
    assert getattr(controller.load_transport(private_transport, digest), "VALUE", None) == 42
    with pytest.raises(ValueError):
        controller.load_transport(private_transport, "0" * 64)


@pytest.mark.parametrize("writable", ["file", "directory"])
def test_writable_materialized_transport_is_rejected(private_transport, writable):
    import hashlib
    digest = hashlib.sha256(private_transport.read_bytes()).hexdigest()
    target = private_transport if writable == "file" else private_transport.parent
    target.chmod(0o700)
    with pytest.raises(ValueError):
        controller.load_transport(private_transport, digest)


def test_private_transport_parent_must_be_root_controlled(private_transport):
    import hashlib
    digest = hashlib.sha256(private_transport.read_bytes()).hexdigest()
    private_transport.parent.parent.chmod(0o775)
    with pytest.raises(ValueError, match="Transport parent is not root controlled"):
        controller.load_transport(private_transport, digest)


def test_rescue_keeps_a_fresh_same_boot_intent():
    intent = {"boot_id": "boot", "monotonic": 1000.0}
    assert not controller.rescue_is_stale(intent, "boot", 1000.0 + controller.RESCUE_STALE_SECONDS - 1)


def test_rescue_treats_old_or_foreign_intent_as_stale():
    intent = {"boot_id": "boot", "monotonic": 1000.0}
    assert controller.rescue_is_stale(intent, "boot", 1000.0 + controller.RESCUE_STALE_SECONDS)
    assert controller.rescue_is_stale(intent, "other-boot", 1000.0)


def run_rescue(tmp_path, monkeypatch, events, live_lock=False, marker=None, stale=False, release=None):
    """Drive main()'s rescue tick against a same-boot intent."""
    import fcntl
    import sys
    import time
    storage = Storage(events)
    storage.state = tmp_path
    storage.marker = marker
    storage.intent = {"boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                      "monotonic": 1000.0 if not stale else 100.0,
                      "capture_id": "wazuh-fixture",
                      "scaled_down": ["master", "worker"]}
    monkeypatch.setattr(controller, "LocalStorage", lambda state, output: storage)
    monkeypatch.setattr(controller, "Cluster", lambda token, ca: API(events))
    monkeypatch.setattr(time, "monotonic", lambda: 2000.0)
    monkeypatch.setattr(sys, "argv", ["capture", "rescue", "--token-file", "token",
                                      "--ca-file", "ca", "--transport-revision", "r",
                                      "--transport-sha256", "s"])
    lock = (tmp_path / "run.lock").open("a")
    if live_lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if release is not None:
        release.append(lambda: fcntl.flock(lock, fcntl.LOCK_UN))
    try:
        controller.main()
    finally:
        lock.close()
    return storage


def test_rescue_recovers_a_fresh_intent_immediately_when_capture_is_inactive(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("must not stop an inactive capture"))
    events = []
    storage = run_rescue(tmp_path, monkeypatch, events)
    assert events == ["scale:1", "ready", "clear", "cleanup"]
    assert storage.intent is None


def test_rescue_recovers_when_the_marker_pid_is_reused_but_the_run_lock_is_free(tmp_path, monkeypatch):
    import os
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("must not stop without a busy run lock"))
    events = []
    storage = run_rescue(tmp_path, monkeypatch, events, stale=True,
                         marker={"capture_id": "wazuh-replacement", "pid": os.getpid()})
    assert events == ["scale:1", "ready", "clear", "cleanup"], \
        "a recycled PID blocked recovery while the run lock was free"
    assert storage.intent is None


def test_rescue_leaves_a_live_capture_holding_the_lock_alone(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("must not stop a live capture"))
    events = []
    storage = run_rescue(tmp_path, monkeypatch, events, live_lock=True)
    assert events == []
    assert storage.intent is not None


def test_rescue_skips_the_stop_when_a_replacement_capture_is_live(tmp_path, monkeypatch):
    import os
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("must not stop a replacement capture"))
    events = []
    storage = run_rescue(tmp_path, monkeypatch, events, live_lock=True, stale=True,
                         marker={"capture_id": "wazuh-replacement", "pid": os.getpid()})
    assert events == [], "rescue touched the cluster for a live replacement"
    assert storage.intent is not None, "rescue changed the stale intent"


def test_rescue_stops_and_recovers_a_hung_capture_with_matching_marker(tmp_path, monkeypatch):
    import subprocess
    calls = []
    release = []

    def stop(args, **kwargs):
        calls.append(args)
        release[0]()

    monkeypatch.setattr(subprocess, "run", stop)
    events = []
    storage = run_rescue(tmp_path, monkeypatch, events, live_lock=True, stale=True,
                         marker={"capture_id": "wazuh-fixture"}, release=release)
    assert calls == [["systemctl", "stop", "wazuh-manager-capture.service"]]
    assert events == ["scale:1", "ready", "clear", "cleanup"]
    assert storage.intent is None


def test_rescue_holds_admission_across_the_stop_decision(tmp_path, monkeypatch):
    import fcntl
    import subprocess
    seen = []
    release = []

    def stop(args, **kwargs):
        lock = (tmp_path / "admission.lock").open("a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            seen.append("free")
        except BlockingIOError:
            seen.append("busy")
        finally:
            lock.close()
        release[0]()

    monkeypatch.setattr(subprocess, "run", stop)
    run_rescue(tmp_path, monkeypatch, [], live_lock=True, stale=True,
               marker={"capture_id": "wazuh-fixture"}, release=release)
    assert seen == ["busy"], "a replacement could start between the marker read and the stop"


def run_capture(tmp_path, monkeypatch, events, fail=False, intent=None):
    """Drive main()'s capture tick with the pipeline replaced by a probe."""
    import sys
    store = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    store.state.mkdir()
    store.output.mkdir()
    if intent is not None:
        store.save_intent(intent, {"master": "rev-master", "worker": "rev-worker"},
                          {"master": "sts-master", "worker": "sts-worker"})
        store.record_scaled_down(controller.MANAGERS)
    monkeypatch.setattr(controller, "LocalStorage", lambda state, output: store)
    monkeypatch.setattr(controller, "Cluster", lambda token, ca: API(events))
    monkeypatch.setattr(controller, "load_transport", lambda *a, **k: object())
    monkeypatch.setattr(controller, "write_freshness",
                        lambda path, receipt: events.append("freshness"))

    def probe(api, storage, transport, retry_freshness=None):
        events.append(("marker", storage.read_run_marker()))
        if fail:
            raise RuntimeError("capture failed")
        retry_freshness({"source_started": 123})
        return {"source_started": 123}

    monkeypatch.setattr(controller, "pipeline", probe)
    monkeypatch.setattr(sys, "argv", ["capture", "capture", "--token-file", "token",
                                      "--ca-file", "ca", "--transport-revision", "r",
                                      "--transport-sha256", "s"])
    controller.main()
    return store


def test_capture_run_marker_lives_only_for_the_invocation(tmp_path, monkeypatch):
    import os
    events = []
    store = run_capture(tmp_path, monkeypatch, events)
    kind, marker = events[0]
    assert kind == "marker"
    assert marker["capture_id"] == store.capture_id
    assert marker["started"] == store.started
    assert marker["pid"] == os.getpid()
    assert marker["boot_id"]
    assert events[1] == "freshness"
    assert not (store.state / "run.json").exists()


def test_capture_run_marker_is_removed_after_failure(tmp_path, monkeypatch):
    events = []
    with pytest.raises(RuntimeError, match="capture failed"):
        run_capture(tmp_path, monkeypatch, events, fail=True)
    assert events[0][1]["capture_id"]
    assert not (tmp_path / "state" / "run.json").exists()


def test_entry_point_publishes_freshness_once_per_receipt(tmp_path, monkeypatch):
    events = []
    run_capture(tmp_path, monkeypatch, events)
    assert events.count("freshness") == 1, \
        "the entry point wrote freshness outside the receipt callback"


def test_capture_restores_surviving_intent_before_archive_work(tmp_path, monkeypatch):
    events = []
    store = run_capture(tmp_path, monkeypatch, events,
                        intent={"master": "uid-master", "worker": "uid-worker"})
    kinds = [event if isinstance(event, str) else event[0] for event in events]
    assert kinds[:2] == ["scale:1", "ready"], \
        "managers were left down while slow transport ran"
    assert kinds[2] == "marker", "archive work started before the managers were restored"
    assert not (store.state / "intent.json").exists()


def test_idle_reclaim_succeeds_without_an_archive_directory(tmp_path):
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    assert controller.reclaim_pending(storage) is True


def test_idle_rescue_releases_locks_before_archive_staging(tmp_path, monkeypatch):
    import fcntl
    import sys
    import time
    storage = Storage([])
    storage.state = tmp_path
    storage.intent = None
    monkeypatch.setattr(controller, "LocalStorage", lambda state, output: storage)
    monkeypatch.setattr(controller, "Cluster", lambda token, ca: API([]))
    monkeypatch.setattr(time, "monotonic", lambda: 2000.0)
    monkeypatch.setattr(sys, "argv", ["capture", "rescue", "--token-file", "token",
                                      "--ca-file", "ca", "--transport-revision", "r",
                                      "--transport-sha256", "s"])
    seen = []

    def staging(store):
        for name in ("admission.lock", "run.lock"):
            lock = (tmp_path / name).open("a")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                seen.append(name + "-free")
            except BlockingIOError:
                seen.append(name + "-busy")
            finally:
                lock.close()

    monkeypatch.setattr(controller, "reclaim_staging", staging)
    controller.main()
    assert seen == ["admission.lock-free", "run.lock-free"], \
        "rescue held a controller lock during archive staging"


def test_rescue_reclaims_staging_and_owned_snapshot_after_intent_clear(tmp_path, monkeypatch):
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    staging = tmp_path / "output" / "managers" / ".incomplete-interrupted"
    staging.mkdir(parents=True)
    record = storage.state / "snapshot.json"
    record.write_text(json.dumps({"name": storage.snapshot_name}))
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        if args[:2] == ["zfs", "list"]:
            return subprocess.CompletedProcess(args, 0, storage.snapshot_name + "\n", "")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    assert controller.reclaim_pending(storage) is True
    assert not staging.exists() and not record.exists()
    assert ["zfs", "destroy", storage.snapshot_name] in commands


def test_reclaim_destroys_the_snapshot_before_consulting_the_archive(tmp_path, monkeypatch):
    import fcntl
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    staging = tmp_path / "output" / "managers" / ".incomplete-live"
    staging.mkdir(parents=True)
    record = storage.state / "snapshot.json"
    record.write_text(json.dumps({"name": storage.snapshot_name}))
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        return subprocess.CompletedProcess(args, 0, storage.snapshot_name + "\n", "")

    monkeypatch.setattr(subprocess, "run", run)
    with (tmp_path / "output" / "capture.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert controller.reclaim_pending(storage) is False
    assert not record.exists(), "the free run lock still left the snapshot retaining blocks"
    assert staging.exists(), "staging was removed while the archive lock was held"
    assert ["zfs", "destroy", storage.snapshot_name] in commands


def test_reclaim_reclaims_the_snapshot_even_when_the_archive_is_unavailable(tmp_path, monkeypatch):
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "missing" / "output")
    storage.state.mkdir()
    record = storage.state / "snapshot.json"
    record.write_text(json.dumps({"name": storage.snapshot_name}))
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        return subprocess.CompletedProcess(args, 0, storage.snapshot_name + "\n", "")

    monkeypatch.setattr(subprocess, "run", run)
    assert controller.reclaim_pending(storage) is True
    assert not record.exists(), "an unreachable archive pinned the fast-pool snapshot"
    assert ["zfs", "destroy", storage.snapshot_name] in commands


def test_slow_successful_recovery_fits_the_configured_unit_budget(monkeypatch):
    import re
    import time
    source = (Path(__file__).parents[2] / "modules/hosts/kepler/wazuh-manager-capture.nix").read_text()
    budget = int(re.search(r'else "(\d+)s"', source).group(1))
    clock = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    cluster = object.__new__(controller.Cluster)

    def request(path):
        clock[0] += controller.API_REQUEST_TIMEOUT_SECONDS
        ready = clock[0] >= controller.WAIT_TIMEOUT_SECONDS
        return {"status": {"conditions": [{"type": "Ready", "status": "True"}]}} if ready else {}

    cluster.request = request
    cluster.wait_ready()
    worst = (controller.STOP_TIMEOUT_SECONDS + 2 * controller.API_REQUEST_TIMEOUT_SECONDS
             + controller.WAIT_TIMEOUT_SECONDS + 2 * controller.API_REQUEST_TIMEOUT_SECONDS
             + controller.ZFS_QUERY_TIMEOUT_SECONDS + controller.ZFS_DESTROY_TIMEOUT_SECONDS)
    assert clock[0] <= controller.WAIT_TIMEOUT_SECONDS + 2 * controller.API_REQUEST_TIMEOUT_SECONDS
    assert worst <= budget


def test_incomplete_export_staging_is_discarded(tmp_path):
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    staging = tmp_path / "output" / "managers" / (".incomplete-" + storage.capture_id)
    staging.mkdir(parents=True)
    storage.discard_incomplete()
    assert not staging.exists()


def test_incomplete_staging_does_not_count_as_an_unconsumed_capture(tmp_path, monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "disk_usage", lambda path: type("Usage", (), {"free": 1 << 40})())
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    managers = tmp_path / "output" / "managers"
    managers.mkdir(parents=True)
    for index in range(3):
        (managers / f".incomplete-capture{index}").mkdir()
    storage.prepare()
    for index in range(3):
        (managers / f"wazuh-capture{index}").mkdir()
    with pytest.raises(RuntimeError, match="Three unconsumed captures"):
        storage.prepare()


def test_failed_staging_reclamation_prevents_scale_down(tmp_path, monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "disk_usage", lambda path: type("Usage", (), {"free": 1 << 40})())
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    managers = tmp_path / "output" / "managers"
    managers.mkdir(parents=True)
    (managers / ".incomplete-orphan").mkdir()

    def fail(path):
        raise OSError("staging is still mounted")

    monkeypatch.setattr(shutil, "rmtree", fail)
    events = []
    with pytest.raises(OSError, match="staging is still mounted"):
        controller.capture(API(events), storage)
    assert "scale:0" not in events, "capture quiesced managers despite failed reclamation"


def test_failed_staging_discard_is_not_suppressed(tmp_path, monkeypatch):
    import shutil
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    staging = tmp_path / "output" / "managers" / (".incomplete-" + storage.capture_id)
    staging.mkdir(parents=True)

    def fail(path):
        raise OSError("staging is still mounted")

    monkeypatch.setattr(shutil, "rmtree", fail)
    with pytest.raises(OSError, match="staging is still mounted"):
        storage.discard_incomplete()


def test_prepare_reclaims_interrupted_export_staging(tmp_path, monkeypatch):
    import shutil
    monkeypatch.setattr(shutil, "disk_usage", lambda path: type("Usage", (), {"free": 1 << 40})())
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    managers = tmp_path / "output" / "managers"
    managers.mkdir(parents=True)
    for index in range(2):
        (managers / f".incomplete-orphan{index}").mkdir()
    storage.prepare()
    assert not any(entry.name.startswith(".incomplete-") for entry in managers.iterdir())


def test_cleanup_clears_record_when_parent_enumeration_confirms_absence(tmp_path, monkeypatch):
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    record = storage.state / "snapshot.json"
    record.write_text(json.dumps({"name": storage.snapshot_name}))

    def run(args, **kwargs):
        if "-r" in args:
            return subprocess.CompletedProcess(args, 0, "fast-pool/data@unrelated\n", "")
        return subprocess.CompletedProcess(
            args, 1, "", "cannot open 'fast-pool/data@wazuh-x': dataset does not exist\n")

    monkeypatch.setattr(subprocess, "run", run)
    storage.cleanup()
    assert not record.exists()


def test_cleanup_keeps_record_when_the_pool_is_not_imported(tmp_path, monkeypatch):
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    record = storage.state / "snapshot.json"
    record.write_text(json.dumps({"name": storage.snapshot_name}))

    def run(args, **kwargs):
        if "-r" in args:
            return subprocess.CompletedProcess(args, 1, "", "cannot open 'fast-pool': no such pool\n")
        return subprocess.CompletedProcess(
            args, 1, "", "cannot open 'fast-pool/data@wazuh-x': dataset does not exist\n")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="retain cleanup record"):
        storage.cleanup()
    assert record.exists(), "an unimported pool must not erase the reclaim name"


def test_cleanup_keeps_record_when_the_parent_still_lists_the_snapshot(tmp_path, monkeypatch):
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    record = storage.state / "snapshot.json"
    record.write_text(json.dumps({"name": storage.snapshot_name}))
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if "-r" in args:
            return subprocess.CompletedProcess(args, 0, storage.snapshot_name + "\n", "")
        return subprocess.CompletedProcess(args, 1, "", "permission denied\n")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="retain cleanup record"):
        storage.cleanup()
    assert record.exists()
    assert not any(call[:2] == ["zfs", "destroy"] for call in calls)


def test_cleanup_keeps_record_when_the_query_fails(tmp_path, monkeypatch):
    import json
    import subprocess
    storage = controller.LocalStorage(tmp_path / "state", tmp_path / "output")
    storage.state.mkdir()
    record = storage.state / "snapshot.json"
    record.write_text(json.dumps({"name": storage.snapshot_name}))
    monkeypatch.setattr(
        subprocess, "run",
        lambda args, **kwargs: subprocess.CompletedProcess(args, 1, "", "permission denied\n"),
    )
    with pytest.raises(RuntimeError, match="Cannot establish task snapshot existence"):
        storage.cleanup()
    assert record.exists()


def test_freshness_uses_completed_backup_source_time(tmp_path):
    path = tmp_path / "wazuh-recovery.prom"
    controller.write_freshness(path, {"source_started": 123})
    assert path.exists(), "verified backup freshness was not published"
    assert path.read_text() == "wazuh_recovery_source_timestamp_seconds 123\n"
    assert path.stat().st_mode & 0o777 == 0o644


def test_invalid_freshness_does_not_replace_prior_evidence(tmp_path):
    path = tmp_path / "wazuh-recovery.prom"
    path.write_text("old")
    with pytest.raises(ValueError):
        controller.write_freshness(path, {"source_started": True})
    assert path.read_text() == "old"


def test_freshness_syncs_the_metric_directory_after_rename(tmp_path, monkeypatch):
    import os
    import stat
    modes = []
    real_fsync = os.fsync

    def fsync(fd):
        modes.append(os.fstat(fd).st_mode)
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    controller.write_freshness(tmp_path / "wazuh-recovery.prom", {"source_started": 123})
    assert any(stat.S_ISDIR(mode) for mode in modes), \
        "the rename was not persisted to the metric directory"


def test_freshness_directory_sync_failure_propagates(tmp_path, monkeypatch):
    import os
    import stat
    real_fsync = os.fsync

    def fsync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError("directory sync failed")
        return real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync)
    with pytest.raises(OSError, match="directory sync failed"):
        controller.write_freshness(tmp_path / "wazuh-recovery.prom", {"source_started": 123})


def manager_pod(role, containers=None):
    claim = f"wazuh-manager-{role}-wazuh-manager-{role}-0"
    return {"metadata": {"uid": "uid-" + role},
            "status": {"conditions": [{"type": "Ready", "status": "True"}]},
            "spec": {
                "volumes": [{"name": f"wazuh-manager-{role}",
                             "persistentVolumeClaim": {"claimName": claim}}],
                "containers": containers if containers is not None else [
                    {"name": controller.MANAGER_CONTAINER,
                     "image": "fixture@" + controller.MANAGER_DIGEST,
                     "volumeMounts": [{"name": f"wazuh-manager-{role}",
                                       "mountPath": controller.MANAGER_DATA_PATH,
                                       "subPath": controller.MANAGER_DATA_SUBPATH}]}]}}


def preflight_cluster(pods=None, index_volume=None, replicas=1):
    cluster = object.__new__(controller.Cluster)
    pods = pods or {}

    def request(path):
        if "applications/wazuh" in path:
            return delegation()
        if controller.BINDINGS["indexer"] in path:
            if index_volume is not None:
                return index_volume
            uid = controller.BINDINGS["indexer"]
            return {"metadata": {"name": "pvc-" + uid}, "status": {"phase": "Bound"},
                    "spec": {"claimRef": {"uid": uid, "name": "wazuh-indexer-wazuh-indexer-0", "namespace": "wazuh"},
                             "csi": {"driver": "nfs.csi.k8s.io", "volumeHandle": f"10.250.0.1#bulk/k8s#pvc-{uid}##",
                                     "volumeAttributes": {"server": "10.250.0.1", "share": "/bulk/k8s", "subdir": "pvc-" + uid}}}}
        for role in controller.MANAGERS:
            claim, volume = binding(role)
            if path.endswith("/pvc-" + controller.BINDINGS[role]):
                return volume
            if "persistentvolumeclaims/" in path and role in path:
                return claim
            if path == cluster.statefulset_path(role):
                return {"metadata": {"name": f"wazuh-manager-{role}",
                                     "uid": "sts-" + role,
                                     "resourceVersion": "rev-" + role},
                        "spec": {"replicas": replicas}, "status": {"replicas": replicas}}
            if path == cluster.pod_path(role):
                return pods.get(role, manager_pod(role))
        raise AssertionError("unexpected API request")

    cluster.request = request
    return cluster


def assert_preflight_ok(cluster=None):
    identities, versions, uids = (cluster or preflight_cluster()).preflight()
    assert identities == {"master": "uid-master", "worker": "uid-worker"}
    assert versions == {"master": "rev-master", "worker": "rev-worker"}
    assert uids == {"master": "sts-master", "worker": "sts-worker"}


def test_preflight_requires_the_named_manager_container_to_run_the_reviewed_digest():
    # A sidecar on the approved digest must not stand in for an unreviewed manager.
    pod = manager_pod("master", [
        {"name": "sidecar", "image": "fixture@" + controller.MANAGER_DIGEST},
        {"name": controller.MANAGER_CONTAINER, "image": "fixture@sha256:" + "0" * 64},
    ])
    with pytest.raises(ValueError, match="healthy at one replica"):
        preflight_cluster({"master": pod}).preflight()
    assert_preflight_ok()


@pytest.mark.parametrize("index_changed", [False, True])
def test_indexer_backing_volume_must_still_match_reviewed_binding(index_changed):
    volume = {"metadata": {"name": "replacement"}} if index_changed else None
    cluster = preflight_cluster(index_volume=volume)
    if index_changed:
        with pytest.raises(ValueError):
            cluster.preflight()
    else:
        assert_preflight_ok(cluster)


def test_preflight_requires_the_manager_data_volume_to_resolve_to_its_claim():
    # A Ready manager on another claim must fail before either manager is scaled.
    pod = manager_pod("master")
    pod["spec"]["volumes"][0]["persistentVolumeClaim"]["claimName"] = \
        "wazuh-manager-worker-wazuh-manager-worker-0"
    with pytest.raises(ValueError, match="reviewed claim"):
        preflight_cluster({"master": pod}).preflight()
    assert_preflight_ok()


def test_preflight_rejects_a_declared_but_unmounted_manager_data_volume():
    pod = manager_pod("master")
    pod["spec"]["containers"][0]["volumeMounts"] = []
    with pytest.raises(ValueError, match="database mount"):
        preflight_cluster({"master": pod}).preflight()


def test_preflight_rejects_the_manager_data_volume_mounted_at_the_wrong_path():
    pod = manager_pod("master")
    pod["spec"]["containers"][0]["volumeMounts"][0]["mountPath"] = "/var/ossec/not-the-database"
    with pytest.raises(ValueError, match="database mount"):
        preflight_cluster({"master": pod}).preflight()


@pytest.mark.parametrize("sub_path", [None, "wazuh/var/ossec/etc"])
def test_preflight_rejects_the_manager_claim_mounted_from_another_subpath(sub_path):
    pod = manager_pod("master")
    mount = pod["spec"]["containers"][0]["volumeMounts"][0]
    if sub_path is None:
        mount.pop("subPath")
    else:
        mount["subPath"] = sub_path
    with pytest.raises(ValueError, match="database mount"):
        preflight_cluster({"master": pod}).preflight()


def test_preflight_rejects_more_than_one_manager_replica_before_intent():
    with pytest.raises(ValueError, match="one replica"):
        preflight_cluster(replicas=2).preflight()
