"""Bounded Kepler capture of the two Wazuh manager PVCs.

The run lock belongs to systemd's root-only state directory. Recovery never
requires a successful backup, only the intent durably written before scaling.
"""


# Recovery and rescue deadlines. The unit budget is 300 s: a 15 s service stop,
# two 10 s scale requests, a 120 s readiness window plus one 20 s poll pair,
# a 10 s snapshot existence check and a 30 s destroy. Each API request has one
# 10 s wall-clock deadline that covers connect, request send, response headers
# and body. A watchdog closes the socket at that deadline, because a socket
# timeout bounds one wait, not a trickling header or body.
STOP_TIMEOUT_SECONDS = 15
API_REQUEST_TIMEOUT_SECONDS = 10
WAIT_TIMEOUT_SECONDS = 120
ZFS_QUERY_TIMEOUT_SECONDS = 10
ZFS_DESTROY_TIMEOUT_SECONDS = 30

# A same-boot intent older than this is treated as abandoned. Rescue may stop
# the unit and run the full recovery path above, so the watchdog sits above
# those deadlines and below the unit's 40-minute capture budget.
RESCUE_STALE_SECONDS = 30 * 60

# Idle rescue may hold the archive lock briefly while removing staging. A
# scheduled capture waits a bounded time instead of missing its run.
BUNDLE_LOCK_WAIT_SECONDS = 60
BUNDLE_LOCK_POLL_SECONDS = 0.25


def rescue_is_stale(intent, boot_id, now):
    return intent.get("boot_id") != boot_id or now - intent["monotonic"] >= RESCUE_STALE_SECONDS


def marker_is_live(marker, boot_id):
    """Whether a run marker still describes a running capture invocation."""
    import os
    if marker.get("boot_id") not in (None, boot_id):
        return False
    pid = marker.get("pid")
    if pid is None:
        return True
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def recover(api, storage):
    intent = storage.read_intent()
    if intent is None:
        return
    owned = tuple(intent.get("scaled_down", ()))
    attempts = intent.get("attempts", {})
    uids = intent.get("uids", {})
    if owned or attempts:
        verify, unresolved, failed = api.restore(owned, attempts, uids)
        if verify:
            try:
                api.wait_ready(verify)
            except Exception:
                # Persist progress per role independently: one failing Pod GET
                # must not hide a role that is already Ready.
                for role in verify:
                    try:
                        if api.ready_roles((role,)):
                            storage.mark_recovered(role)
                    except Exception:
                        pass
                raise RuntimeError("Manager readiness did not pass; intent retained") from None
            for role in verify:
                storage.mark_recovered(role)
        if failed or unresolved:
            raise RuntimeError("Manager recovery incomplete; explicit reconciliation required")
    storage.clear_intent()


def lock_with_wait(lock, seconds=BUNDLE_LOCK_WAIT_SECONDS):
    """Take an exclusive flock, waiting a bounded time for short contention."""
    import fcntl
    import time
    deadline = time.monotonic() + seconds
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(BUNDLE_LOCK_POLL_SECONDS)


def reclaim_staging(storage):
    """Remove interrupted staging under the export lock alone, if reachable."""
    import fcntl
    if not storage.output.is_dir():
        # No archive volume (or not yet created); there is nothing to reclaim.
        return True
    with (storage.output / "capture.lock").open("a") as export_lock:
        try:
            fcntl.flock(export_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        storage.reclaim_incomplete()
        return True


def reclaim_pending(storage):
    """Reclaim after an interrupted run: snapshot under run lock, then staging."""
    import fcntl
    with (storage.state / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        storage.cleanup()
    return reclaim_staging(storage)


def capture(api, storage):
    if storage.read_intent() is not None:
        raise RuntimeError("Unrecovered capture intent; recovery must run first")
    identities, versions, uids = api.preflight()
    storage.prepare()
    storage.save_intent(identities, versions, uids)
    stopped = []
    try:
        # Record the attempt (with its precondition) before the PATCH: a crash
        # before sending leaves an unchanged object that recovery can fence; a
        # conflicting PATCH is an operator change and is rolled back out.
        for role in MANAGERS:
            # Invalidate before recording the attempt: a failed invalidation
            # must leave no attempt, so recovery has nothing to scale.
            storage.invalidate_shutdown_marker(role)
            storage.record_scale_attempt(role, versions[role])
            try:
                api.scale(0, roles=(role,), versions=versions)
            except Conflict:
                storage.clear_scale_attempt(role)
                raise
            storage.record_scaled_down(stopped + [role])
            stopped.append(role)
        api.wait_stopped()
        storage.verify_shutdown(identities)
        storage.snapshot()
    finally:
        recover(api, storage)
    try:
        storage.export(identities)
    except BaseException:
        # The partial directory is never consumable and counts against the
        # three-capture budget, so a failure must not leave it behind.
        storage.discard_incomplete()
        raise
    # The archive no longer reads the snapshot; release the fast-pool blocks
    # before delivery, which may stall on transport for the whole unit budget.
    storage.cleanup()


def pipeline(api, storage, transport, retry_freshness=None):
    # Undelivered pairs from earlier runs are retried under the shared capture
    # lock before a new capture may quiesce the managers again. Each successful
    # retry publishes its own freshness before its record is removed.
    storage.retry_pending(transport, retry_freshness)
    selected = transport.select_index_capture()
    storage.begin_delivery(selected["index_capture"])
    try:
        capture(api, storage)
    except BaseException:
        # A published archive is retryable delivery, not a broken capture; keep
        # its pair. Only an unpublished export is discarded.
        if not storage.archive_published():
            storage.abandon_delivery()
        raise
    return storage.deliver_current(transport, retry_freshness)


def load_transport(path, expected_sha256):
    import hashlib
    import os
    import re
    import stat
    import types
    from pathlib import Path
    path = Path(path)
    if (path.name != "wazuh-backup.py" or not re.fullmatch(r"[0-9a-f]{40}", path.parent.name)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256)):
        raise ValueError("Invalid reviewed transport identity")
    parent = os.open(path.parent.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(parent)
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError("Transport parent is not root controlled")
        release = os.open(path.parent.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            info = os.fstat(release)
            if info.st_uid != 0 or info.st_mode & 0o222:
                raise ValueError("Transport release is writable or not root owned")
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=release)
            with os.fdopen(fd, "rb") as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o222:
                    raise ValueError("Transport file is writable or not root owned")
                data = source.read(131073)
        finally:
            os.close(release)
    finally:
        os.close(parent)
    if len(data) > 131072 or hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError("Materialized transport differs from reviewed SHA256")
    module = types.ModuleType("wazuh_published_transport")
    # Execute the verified bytes, not a second pathname read or a cached pyc.
    exec(compile(data, str(path), "exec"), module.__dict__)
    return module


def write_freshness(path, receipt):
    import os
    import tempfile
    import time
    stamp = receipt.get("source_started")
    if type(stamp) is not int or not 0 < stamp <= int(time.time()):
        raise ValueError("Invalid successful backup source timestamp")
    fd, temporary = tempfile.mkstemp(prefix=".wazuh-recovery-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as output:
            output.write(f"wazuh_recovery_source_timestamp_seconds {stamp}\n")
            output.flush()
            os.fchmod(output.fileno(), 0o644)
            os.fsync(output.fileno())
        os.replace(temporary, path)
        # Persist the directory entry from the rename before the caller drops
        # the pending pair, so a power loss cannot keep the dequeue but lose
        # the acknowledged freshness.
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


MANAGERS = ("master", "worker")
MANAGER_CONTAINER = "wazuh-manager"
MANAGER_DATA_PATH = "/var/ossec/queue"
MANAGER_DATA_SUBPATH = "wazuh/var/ossec/queue"
MANAGER_DIGEST = "sha256:8665c9807a5765253c79e4b072a1b7462c997bd69be949118a8d82ce44dd33e9"
AUTHD_FINGERPRINT = "3D:53:33:FB:58:6F:22:DA:2A:72:71:23:9F:F4:3A:EB:B0:F9:20:3F:35:2D:0A:66:76:94:00:B4:34:9B:05:27".replace(":", "")
FAST_ROOT = "/fast"
BINDINGS = {
    "master": "24bb0968-7b98-463a-af73-249a186fddc8",
    "worker": "f310f72b-ce47-44df-929f-1fdf16c145be",
    "indexer": "4c197eed-4b28-431b-bb4c-99e17fc3d460",
}


def shutdown_marker_path(role):
    return f"{FAST_ROOT}/k8s/pvc-{BINDINGS[role]}/wazuh/var/ossec/queue/{MARKER_NAME}"


def open_queue_directory(role):
    """Open the manager queue dir without following any filesystem symlink."""
    import os
    directory = os.open(FAST_ROOT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in ("k8s", f"pvc-{BINDINGS[role]}", "wazuh", "var", "ossec", "queue"):
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=directory)
            os.close(directory)
            directory = child
        result, directory = directory, None
        return result
    finally:
        if directory is not None:
            os.close(directory)


def check_retention(role, statefulset):
    """Scaling to zero deletes claims only when the StatefulSet opts in.

    Returns the object version that the scale PATCH must still match.
    """
    policy = statefulset.get("spec", {}).get("persistentVolumeClaimRetentionPolicy")
    if statefulset.get("metadata", {}).get("name") != f"wazuh-manager-{role}":
        raise ValueError("Cannot verify manager claim retention")
    # The API defaults both fields to Retain, so an absent policy or field keeps
    # the live claim. Any other value deletes it on scale-down.
    if policy is not None and (not isinstance(policy, dict)
                               or policy.get("whenScaled", "Retain") != "Retain"):
        raise ValueError("Manager claim retention deletes claims on scale-down")
    version = statefulset["metadata"].get("resourceVersion")
    if not isinstance(version, str) or not version:
        raise ValueError("Cannot verify manager claim retention")
    return version


def resource_version(role, statefulset):
    """An object's version for a conditional PATCH; fail closed if unreadable."""
    if statefulset.get("metadata", {}).get("name") != f"wazuh-manager-{role}":
        raise ValueError("Cannot verify manager identity")
    version = statefulset["metadata"].get("resourceVersion")
    if not isinstance(version, str) or not version:
        raise ValueError("Cannot verify manager identity")
    return version


def resource_uid(role, statefulset):
    """An object's UID for ownership; fail closed if unreadable."""
    if statefulset.get("metadata", {}).get("name") != f"wazuh-manager-{role}":
        raise ValueError("Cannot verify manager identity")
    uid = statefulset["metadata"].get("uid")
    if not isinstance(uid, str) or not uid:
        raise ValueError("Cannot verify manager identity")
    return uid


def check_pod_claim(role, pod):
    """The manager container must mount the reviewed claim directory."""
    name = f"wazuh-manager-{role}-wazuh-manager-{role}-0"
    volumes = {volume.get("name"): volume for volume in pod.get("spec", {}).get("volumes", [])}
    containers = [c for c in pod.get("spec", {}).get("containers", [])
                  if c.get("name") == MANAGER_CONTAINER]
    mounts = [mount for mount in containers[0].get("volumeMounts", [])
              if mount.get("mountPath") == MANAGER_DATA_PATH
              and mount.get("subPath") == MANAGER_DATA_SUBPATH] if len(containers) == 1 else []
    claim = (volumes.get(mounts[0].get("name"), {}).get("persistentVolumeClaim")
             if len(mounts) == 1 else None)
    if not isinstance(claim, dict) or claim.get("claimName") != name:
        raise ValueError("Manager database mount does not resolve to the reviewed claim")


def check_delegation(application):
    spec = application.get("spec", {})
    if "RespectIgnoreDifferences=true" not in spec.get("syncPolicy", {}).get("syncOptions", []):
        raise ValueError("Argo does not delegate replica reconciliation")
    rules = spec.get("ignoreDifferences", [])
    for role in MANAGERS:
        expected = {"group": "apps", "kind": "StatefulSet", "namespace": "wazuh",
                    "name": f"wazuh-manager-{role}", "jsonPointers": ["/spec/replicas"]}
        if expected not in rules:
            raise ValueError("Missing exact manager replica delegation")


def check_volume(role, volume):
    uid = BINDINGS[role]
    name = ("wazuh-indexer-wazuh-indexer-0" if role == "indexer"
            else f"wazuh-manager-{role}-wazuh-manager-{role}-0")
    root = "/bulk/k8s" if role == "indexer" else "/fast/k8s"
    try:
        valid = (volume["metadata"]["name"] == f"pvc-{uid}"
                 and volume["status"]["phase"] == "Bound"
                 and volume["spec"]["claimRef"]["uid"] == uid
                 and volume["spec"]["claimRef"]["name"] == name
                 and volume["spec"]["claimRef"]["namespace"] == "wazuh"
                 and volume["spec"]["csi"]["driver"] == "nfs.csi.k8s.io"
                 and volume["spec"]["csi"]["volumeHandle"] == f"10.250.0.1#{root[1:]}#pvc-{uid}##"
                 and all(volume["spec"]["csi"]["volumeAttributes"].get(key) == value
                         for key, value in {"server": "10.250.0.1", "share": root,
                                            "subdir": f"pvc-{uid}"}.items()))
    except KeyError:
        valid = False
    if not valid:
        raise ValueError("Wazuh backing volume differs from reviewed binding")


def check_binding(role, claim, volume):
    uid = BINDINGS[role]
    name = f"wazuh-manager-{role}-wazuh-manager-{role}-0"
    try:
        valid = (claim["metadata"]["uid"] == uid
                 and claim["metadata"]["name"] == name
                 and claim["status"]["phase"] == "Bound"
                 and claim["spec"]["volumeName"] == f"pvc-{uid}")
    except KeyError:
        valid = False
    if not valid:
        raise ValueError("Wazuh PVC differs from reviewed identity")
    check_volume(role, volume)


class Conflict(RuntimeError):
    """A conditional scale PATCH lost to a concurrent StatefulSet update."""


class Cluster:
    """Only named GETs and the two scale PATCHes; token never reaches argv."""

    endpoint = "https://192.168.10.245:6443"

    def __init__(self, token_file, ca_file):
        import ssl
        from pathlib import Path
        self.token_file = Path(token_file)
        self.context = ssl.create_default_context(cafile=ca_file)

    def request(self, path, replicas=None, resource_version=None):
        import http.client
        import json
        import socket
        import threading
        import time
        import urllib.parse
        token = self.token_file.read_text().strip()
        if not token or "\n" in token:
            raise ValueError("Missing or malformed runtime token")
        payload = None
        if replicas is not None:
            scale = {"spec": {"replicas": replicas}}
            if resource_version is not None:
                scale["metadata"] = {"resourceVersion": resource_version}
            payload = json.dumps(scale).encode()
        headers = {"Authorization": "Bearer " + token,
                   "Content-Type": "application/merge-patch+json"}
        endpoint = urllib.parse.urlsplit(self.endpoint)
        deadline = time.monotonic() + API_REQUEST_TIMEOUT_SECONDS
        message = f"API request exceeded its {API_REQUEST_TIMEOUT_SECONDS} s deadline"
        timed_out = threading.Event()
        finished = threading.Event()
        connection = None
        sock = None
        timer = None
        try:
            remaining = max(deadline - time.monotonic(), 0.001)
            if endpoint.scheme == "https":
                connection = http.client.HTTPSConnection(
                    endpoint.hostname, endpoint.port, timeout=remaining, context=self.context)
            else:
                connection = http.client.HTTPConnection(
                    endpoint.hostname, endpoint.port, timeout=remaining)

            def expire():
                timed_out.set()
                # Close once a live socket exists. A connect or TLS wrap publishes
                # it only when it returns, so poll briefly instead of closing
                # nothing and letting the transport continue.
                while not finished.is_set():
                    current = sock if sock is not None else connection.sock
                    if current is not None:
                        # A close alone does not reliably interrupt a blocked
                        # recv on Linux; shutdown does. A detached socket reports
                        # EBADF, so keep looking for its replacement.
                        try:
                            current.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            current = None
                        if current is not None:
                            try:
                                current.close()
                            except OSError:
                                pass
                            return
                    finished.wait(0.01)

            # Planned from the deadline, and cancelled and joined in finally, so
            # a finished request never leaves a timer behind.
            timer = threading.Timer(max(deadline - time.monotonic(), 0), expire)
            timer.daemon = True
            timer.start()
            # Own the connect: http.client's HTTPS connect detaches the raw socket
            # before the handshake, so the watchdog could not reach it and the
            # handshake would get a fresh timeout. Publish the live TLS socket
            # first and give the handshake only the time that is left.
            sock = socket.create_connection(
                (endpoint.hostname, endpoint.port),
                timeout=max(deadline - time.monotonic(), 0.001))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            if endpoint.scheme == "https":
                sock = self.context.wrap_socket(
                    sock, server_hostname=endpoint.hostname, do_handshake_on_connect=False)
                sock.settimeout(max(deadline - time.monotonic(), 0.001))
                sock.do_handshake()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            sock.settimeout(remaining)
            # A non-None sock makes http.client skip its own unsafe connect.
            connection.sock = sock
            connection.request("GET" if replicas is None else "PATCH", path,
                               body=payload, headers=headers)
            response = connection.getresponse()
            if response.status == 404 and replicas is None:
                return None
            if response.status == 409:
                raise Conflict("Kubernetes API rejected named request: HTTP 409")
            if not 200 <= response.status < 300:
                raise RuntimeError(
                    f"Kubernetes API rejected named request: HTTP {response.status}")
            body = bytearray()
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                # The watchdog interrupts a blocked read at the deadline; the
                # connect timeout already bounds any single wait.
                chunk = response.read1(65_536)
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > 1_048_576:
                    raise ValueError("API response exceeds metadata bound")
            return json.loads(body)
        except TimeoutError:
            raise TimeoutError(message) from None
        except (OSError, http.client.HTTPException, ValueError):
            # The watchdog forces socket/read failures; surface one deadline error.
            if timed_out.is_set():
                raise TimeoutError(message) from None
            raise
        finally:
            finished.set()
            if timer is not None:
                timer.cancel()
                timer.join()
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            if connection is not None:
                connection.close()

    @staticmethod
    def pod_path(role):
        return f"/api/v1/namespaces/wazuh/pods/wazuh-manager-{role}-0"

    @staticmethod
    def scale_path(role):
        return f"/apis/apps/v1/namespaces/wazuh/statefulsets/wazuh-manager-{role}/scale"

    @staticmethod
    def statefulset_path(role):
        return f"/apis/apps/v1/namespaces/wazuh/statefulsets/wazuh-manager-{role}"

    def preflight(self):
        check_delegation(self.request("/apis/argoproj.io/v1alpha1/namespaces/argocd/applications/wazuh") or {})
        check_volume("indexer", self.request(f"/api/v1/persistentvolumes/pvc-{BINDINGS['indexer']}") or {})
        identities = {}
        versions = {}
        uids = {}
        for role in MANAGERS:
            name = f"wazuh-manager-{role}-wazuh-manager-{role}-0"
            check_binding(role,
                          self.request(f"/api/v1/namespaces/wazuh/persistentvolumeclaims/{name}") or {},
                          self.request(f"/api/v1/persistentvolumes/pvc-{BINDINGS[role]}") or {})
            statefulset = self.request(self.statefulset_path(role)) or {}
            pod = self.request(self.pod_path(role)) or {}
            if (statefulset.get("spec", {}).get("replicas") != 1
                    or statefulset.get("status", {}).get("replicas") != 1
                    or not self.ready(pod)
                    or not any(c.get("name") == MANAGER_CONTAINER
                               and c.get("image", "").endswith("@" + MANAGER_DIGEST)
                               for c in pod.get("spec", {}).get("containers", []))):
                raise ValueError("Both named managers must be healthy at one replica")
            check_pod_claim(role, pod)
            identities[role] = pod["metadata"]["uid"]
            versions[role] = check_retention(role, statefulset)
            uids[role] = resource_uid(role, statefulset)
        # The replica count, retention policy and object identity are validated
        # at the same version, which every scale-down PATCH then pins.
        return identities, versions, uids

    @staticmethod
    def ready(pod):
        return (bool(pod)
                and not pod.get("metadata", {}).get("deletionTimestamp")
                and any(c.get("type") == "Ready" and c.get("status") == "True"
                        for c in pod.get("status", {}).get("conditions", [])))

    def restore(self, owned, attempts, uids):
        """Attempt each recorded role independently; report every outcome.

        Owned roles are scaled back to one. An attempt whose object is still at
        the attempted version is fenced with a conditional write, so a delayed
        scale-down PATCH can no longer commit. A zero that cannot be attributed
        to this controller, or a StatefulSet whose UID changed, is left for
        explicit reconciliation.
        """
        verify, unresolved, failed = [], [], []
        for role in MANAGERS:
            if role not in owned and role not in attempts:
                continue
            try:
                statefulset = self.request(self.statefulset_path(role)) or {}
                replicas = statefulset.get("spec", {}).get("replicas")
                version = resource_version(role, statefulset)
                expected_uid = uids.get(role)
                if expected_uid is not None and resource_uid(role, statefulset) != expected_uid:
                    # A recreated StatefulSet is not the object we stopped.
                    unresolved.append(role)
                    continue
                if role in owned:
                    if replicas == 0:
                        self.request(self.scale_path(role), 1, version)
                    # Any surviving count, including an operator's scale above
                    # one, is left alone but still needs its named Pod Ready.
                    verify.append(role)
                elif replicas in (0, 1) and version == attempts.get(role):
                    # The object is unchanged since the attempt, so the PATCH
                    # may still land; fence it with a conditional write and
                    # require the version to move before trusting the fence.
                    self.request(self.scale_path(role), 1, version)
                    current = self.request(self.statefulset_path(role)) or {}
                    current_replicas = current.get("spec", {}).get("replicas")
                    if (resource_version(role, current) == version
                            or not isinstance(current_replicas, int)
                            or current_replicas < 1):
                        # A no-op PATCH did not bump the version, or the
                        # delayed stop committed and left zero replicas; in
                        # both cases keep the intent.
                        unresolved.append(role)
                    else:
                        verify.append(role)
                elif replicas == 0:
                    # A zero this controller cannot prove it caused.
                    unresolved.append(role)
                elif replicas >= 1:
                    verify.append(role)
            except Exception:
                failed.append(role)
        return verify, unresolved, failed

    def scale(self, replicas, roles=MANAGERS, versions=None):
        # A scale-down pins the StatefulSet version whose replica count and
        # retention policy preflight validated. A concurrent change then
        # conflicts instead of scaling an operator's extra replica to zero.
        failures = []
        for role in roles:
            try:
                self.request(self.scale_path(role), replicas,
                             versions[role] if versions is not None else None)
            except Conflict:
                raise
            except Exception:
                failures.append(role)
        if failures:
            raise RuntimeError("Scale failed for " + ", ".join(failures))

    def ready_roles(self, roles):
        """Roles whose named Pod is Ready right now, for progress persistence."""
        return [role for role in roles
                if self.ready(self.request(self.pod_path(role)))]

    def wait(self, ready, roles=MANAGERS):
        import time
        deadline = time.monotonic() + WAIT_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            pods = [self.request(self.pod_path(role)) for role in roles]
            if all(self.ready(pod) for pod in pods) if ready else all(pod is None for pod in pods):
                return
            time.sleep(2)
        raise TimeoutError("Named manager readiness/termination deadline exceeded")

    def wait_stopped(self):
        self.wait(False)

    def wait_ready(self, roles=MANAGERS):
        self.wait(True, roles)


def atomic_json(path, value):
    """Replace private state and persist its directory before external mutation."""
    import json
    import os
    import tempfile
    fd, temporary = tempfile.mkstemp(prefix=".capture-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as output:
            json.dump(value, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def check_shutdown(proof, uid, started, now):
    if (proof.get("schema") != 1 or proof.get("pod_uid") != uid
            or proof.get("wazuh_databases_gracefully_stopped") is not True
            or type(proof.get("stopped_at")) is not int
            or not started <= proof["stopped_at"] <= now):
        raise ValueError("Missing current graceful Wazuh shutdown proof")


# The shutdown proof is one small JSON object. Bound it before decoding so a
# FIFO cannot stall recovery and an oversized file cannot exhaust the unit.
SHUTDOWN_MARKER_MAX_BYTES = 4096
MARKER_NAME = ".host-integrity-stop.json"
# client.keys is a small enrollment list; bound the snapshot/live comparison.
ENROLLMENT_MAX_BYTES = 65536


def read_shutdown_marker(role):
    """Read the proof without following a symlink or blocking on a FIFO."""
    import json
    import os
    import stat
    directory = open_queue_directory(role)
    try:
        fd = os.open(MARKER_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=directory)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > SHUTDOWN_MARKER_MAX_BYTES:
                raise ValueError("Wazuh shutdown proof is not a bounded regular file")
            with os.fdopen(fd, "rb") as source:
                fd = None
                data = source.read(SHUTDOWN_MARKER_MAX_BYTES + 1)
        finally:
            if fd is not None:
                os.close(fd)
    finally:
        os.close(directory)
    if len(data) > SHUTDOWN_MARKER_MAX_BYTES:
        raise ValueError("Wazuh shutdown proof is not a bounded regular file")
    return json.loads(data)


def read_bounded_file(path, limit):
    """Read a regular file without following symlinks or blocking on a FIFO."""
    import os
    import stat
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Unsafe bounded file")
        with os.fdopen(fd, "rb") as source:
            fd = None
            data = source.read(limit + 1)
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > limit:
        raise ValueError("Unsafe bounded file")
    return data


def remove_staging(path):
    """Remove one staging tree; only an already absent path is not an error."""
    import shutil
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass


# The pinned transport publishes this durable receipt (keyed by the index
# capture name) after encrypted readback, before retiring the producer
# artifacts. A missing manager directory is reconciled against it.
PROOF_ROOT = "/bulk/k8s/wazuh-recovery-proof"


def read_delivery_receipt(index_capture):
    """Read the transport's encrypted-publication receipt, or None."""
    import json
    import os
    import stat
    path = os.path.join(PROOF_ROOT, os.path.basename(str(index_capture)) + ".json")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        # Only a definitively absent receipt proves the pair was not delivered.
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ValueError("Invalid transport receipt")
        with os.fdopen(fd, "rb") as source:
            fd = None
            data = source.read(65537)
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > 65536:
        raise ValueError("Invalid transport receipt")
    try:
        receipt = json.loads(data)
    except ValueError:
        raise ValueError("Invalid transport receipt") from None
    if not isinstance(receipt, dict) or type(receipt.get("source_started")) is not int:
        raise ValueError("Invalid transport receipt")
    return receipt


class LocalStorage:
    def __init__(self, state, output):
        import time
        import uuid
        from pathlib import Path
        self.state = Path(state)
        self.output = Path(output)
        self.started = int(time.time())
        self.capture_id = "wazuh-" + uuid.uuid4().hex
        self.snapshot_name = "fast-pool/data@" + self.capture_id

    def reclaim_incomplete(self, keep=None):
        managers = self.output / "managers"
        if not managers.exists():
            return
        for entry in managers.iterdir():
            if entry.name.startswith(".incomplete-") and entry.name != keep:
                remove_staging(entry)

    def prepare(self):
        import shutil
        # Interrupted exports leave staging that no exception handler reclaimed.
        self.reclaim_incomplete(".incomplete-" + self.capture_id)
        # Whole-dataset snapshot COW and archive space must both have headroom.
        minimum = 24 * 1024**3
        if shutil.disk_usage("/fast").free < minimum or shutil.disk_usage(self.output).free < minimum:
            raise RuntimeError("Insufficient capture headroom")
        consumed = [
            entry for entry in (self.output / "managers").iterdir()
            if not entry.name.startswith(".incomplete-")
        ]
        if len(consumed) >= 3:
            raise RuntimeError("Three unconsumed captures; transport must drain them before capture")
        if (self.state / "snapshot.json").exists():
            raise RuntimeError("Previous task snapshot needs recovery cleanup")

    def save_intent(self, identities, versions, uids):
        import time
        from pathlib import Path
        atomic_json(self.state / "intent.json", {"schema": 1, "started": self.started,
                                                "monotonic": time.monotonic(),
                                                "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                                                "capture_id": self.capture_id,
                                                "identities": identities,
                                                "versions": versions,
                                                "uids": uids,
                                                "scaled_down": [],
                                                "recovered": [],
                                                "attempts": {}})

    def mark_recovered(self, role):
        """Move a Ready role out of the actionable recovery sets."""
        intent = self.read_intent()
        if intent is None:
            return
        intent["scaled_down"] = [item for item in intent.get("scaled_down", [])
                                 if item != role]
        intent.setdefault("attempts", {}).pop(role, None)
        recovered = intent.setdefault("recovered", [])
        if role not in recovered:
            recovered.append(role)
        atomic_json(self.state / "intent.json", intent)

    def record_scale_attempt(self, role, version):
        intent = self.read_intent()
        if intent is None:
            raise RuntimeError("Capture intent disappeared during scale-down")
        intent.setdefault("attempts", {})[role] = version
        atomic_json(self.state / "intent.json", intent)

    def clear_scale_attempt(self, role):
        intent = self.read_intent()
        if intent is None:
            return
        intent.setdefault("attempts", {}).pop(role, None)
        atomic_json(self.state / "intent.json", intent)

    def record_scaled_down(self, roles):
        intent = self.read_intent()
        if intent is None:
            raise RuntimeError("Capture intent disappeared during scale-down")
        intent["scaled_down"] = list(roles)
        atomic_json(self.state / "intent.json", intent)

    def read_intent(self):
        import json
        path = self.state / "intent.json"
        return json.loads(path.read_text()) if path.exists() else None

    def clear_intent(self):
        import os
        (self.state / "intent.json").unlink()
        directory = os.open(self.state, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def write_run_marker(self):
        import os
        from pathlib import Path
        atomic_json(self.state / "run.json", {
            "schema": 1,
            "capture_id": self.capture_id,
            "started": self.started,
            "pid": os.getpid(),
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        })

    def read_run_marker(self):
        import json
        path = self.state / "run.json"
        return json.loads(path.read_text()) if path.exists() else None

    def clear_run_marker(self):
        import os
        path = self.state / "run.json"
        if not path.exists():
            return
        path.unlink()
        directory = os.open(self.state, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def invalidate_shutdown_marker(self, role):
        """Remove any previous proof through the trusted queue directory fd."""
        import os
        directory = open_queue_directory(role)
        try:
            try:
                os.unlink(MARKER_NAME, dir_fd=directory)
            except FileNotFoundError:
                return
            os.fsync(directory)
        finally:
            os.close(directory)

    def verify_shutdown(self, identities):
        import time
        for role in MANAGERS:
            check_shutdown(read_shutdown_marker(role), identities[role], self.started, int(time.time()))

    def snapshot(self):
        import subprocess
        # Persist the exact name first: rescue may destroy only this task's name.
        atomic_json(self.state / "snapshot.json", {"name": self.snapshot_name})
        subprocess.run(["zfs", "snapshot", self.snapshot_name], check=True, timeout=30,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def cleanup(self):
        import json
        import os
        import re
        import subprocess
        path = self.state / "snapshot.json"
        if not path.exists():
            return
        name = json.loads(path.read_text())["name"]
        if not re.fullmatch(r"fast-pool/data@wazuh-[0-9a-f]{32}", name):
            raise ValueError("Refusing cleanup of an unowned snapshot name")
        exists = subprocess.run(["zfs", "list", "-H", "-t", "snapshot", "-o", "name", name],
                                capture_output=True, text=True, timeout=ZFS_QUERY_TIMEOUT_SECONDS)
        if exists.returncode == 0:
            subprocess.run(["zfs", "destroy", name], check=True, timeout=ZFS_DESTROY_TIMEOUT_SECONDS,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            # A missing name and an unimported pool produce the same diagnostic,
            # and recovery does not require /fast. Only a successful enumeration
            # of the parent dataset proves the named snapshot is absent; without
            # that proof keep the name for a later tick to reclaim.
            listed = subprocess.run(
                ["zfs", "list", "-H", "-r", "-t", "snapshot", "-o", "name", "fast-pool/data"],
                capture_output=True, text=True, timeout=ZFS_QUERY_TIMEOUT_SECONDS)
            if listed.returncode != 0 or name in listed.stdout.splitlines():
                raise RuntimeError("Cannot establish task snapshot existence; retain cleanup record")
        # Absence is confirmed (or the destroy succeeded): drop the record durably.
        path.unlink()
        directory = os.open(self.state, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    def discard_incomplete(self):
        remove_staging(self.output / "managers" / (".incomplete-" + self.capture_id))

    def read_pending(self):
        import json
        path = self.state / "pending.json"
        return json.loads(path.read_text()) if path.exists() else []

    def write_pending(self, records):
        atomic_json(self.state / "pending.json", records)

    def begin_delivery(self, index_capture):
        """Persist the selected pair before quiescing; a crash then keeps it."""
        self.write_pending(self.read_pending() + [
            {"capture_id": self.capture_id, "index_capture": index_capture}])

    def abandon_delivery(self):
        self.write_pending([record for record in self.read_pending()
                            if record.get("capture_id") != self.capture_id])

    def archive_published(self):
        return (self.output / "managers" / self.capture_id).is_dir()

    def retry_pending(self, transport, on_receipt=None):
        """Deliver pending pairs, publishing each receipt before dropping its record."""
        records = self.read_pending()
        for position, record in enumerate(records):
            directory = self.output / "managers" / record["capture_id"]
            if not directory.is_dir():
                # The transport retires consumed artifacts after encrypted
                # readback, so a missing directory can still be a delivered
                # pair. Reconcile against its durable publication receipt and
                # publish freshness before dropping the record.
                receipt = read_delivery_receipt(record["index_capture"])
                if receipt is not None and on_receipt is not None:
                    on_receipt(receipt)
                self.write_pending(records[position + 1:])
                continue
            try:
                receipt = transport.assemble(directory, record["index_capture"])
            except Exception:
                self.write_pending(records[position:])
                raise
            # Publish freshness first: a crash or metric failure must leave the
            # acknowledged pair queued rather than losing its only record.
            if on_receipt is not None:
                on_receipt(receipt)
            self.write_pending(records[position + 1:])

    def deliver_current(self, transport, on_receipt=None):
        record = next((record for record in self.read_pending()
                       if record.get("capture_id") == self.capture_id), None)
        if record is None:
            raise RuntimeError("Selected capture was not recorded for delivery")
        receipt = transport.assemble(self.output / "managers" / self.capture_id,
                                     record["index_capture"])
        # Publish freshness before dropping the pair, exactly like a retry.
        if on_receipt is not None:
            on_receipt(receipt)
        self.abandon_delivery()
        return receipt

    def export(self, identities):
        import hashlib
        import os
        import resource
        import subprocess
        import time
        from pathlib import Path
        directory = self.output / "managers" / (".incomplete-" + self.capture_id)
        directory.mkdir(mode=0o700, parents=True)
        checksums = {}
        intervals = {}
        remaining = 12 * 1024**3
        for role in MANAGERS:
            archive = directory / f"manager-{role}.tar"
            source = Path(f"/fast/.zfs/snapshot/{self.capture_id}/k8s/pvc-{BINDINGS[role]}")
            started = int(time.time())
            def limit():
                resource.setrlimit(resource.RLIMIT_FSIZE, (remaining, remaining))
            with archive.open("xb") as output:
                os.chmod(archive, 0o600)
                subprocess.run(["tar", "--one-file-system", "--numeric-owner", "-cf", "-", "-C", str(source), "."],
                               stdout=output, stderr=subprocess.DEVNULL, timeout=180, check=True,
                               preexec_fn=limit)
                output.flush()
                os.fsync(output.fileno())
            remaining -= archive.stat().st_size
            with archive.open("rb") as data:
                checksums[archive.name] = hashlib.file_digest(data, "sha256").hexdigest()
            intervals[archive.name] = {"started": started, "completed": int(time.time())}
        snapshot_root = Path(f"/fast/.zfs/snapshot/{self.capture_id}/k8s")
        for role in MANAGERS:
            old = snapshot_root / f"pvc-{BINDINGS[role]}/wazuh/var/ossec/etc/client.keys"
            current = Path(f"/fast/k8s/pvc-{BINDINGS[role]}/wazuh/var/ossec/etc/client.keys")
            if hashlib.sha256(read_bounded_file(old, ENROLLMENT_MAX_BYTES)).digest() != \
                    hashlib.sha256(read_bounded_file(current, ENROLLMENT_MAX_BYTES)).digest():
                raise ValueError("Manager enrollment identities changed during capture")
        cert = snapshot_root / f"pvc-{BINDINGS['master']}/wazuh/var/ossec/etc/sslmanager.cert"
        result = subprocess.run(["openssl", "x509", "-in", str(cert), "-noout", "-fingerprint", "-sha256"],
                                capture_output=True, check=True, timeout=10)
        fingerprint = result.stdout.decode().strip().split("=", 1)[-1].replace(":", "")
        if fingerprint != AUTHD_FINGERPRINT:
            raise ValueError("Enrollment public certificate differs from approved pin")
        atomic_json(directory / "manager-capture.json", {
            "schema": 1, "capture_id": self.capture_id, "started": self.started,
            "completed": int(time.time()), "sha256": checksums, "intervals": intervals,
            "pod_uids": identities, "wazuh_databases_gracefully_stopped": True,
            "managers_recovered": True,
            "filebeat_consistency": "not-proven", "identities_preserved": True,
            "manager_image_digest": MANAGER_DIGEST,
            "authd_sha256": AUTHD_FINGERPRINT,
        })
        published = self.output / "managers" / self.capture_id
        os.rename(directory, published)
        parent = os.open(published.parent, os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
        atomic_json(self.output / "current-manager.json", {"capture_id": self.capture_id})


def main():
    import argparse
    import fcntl
    import os
    import subprocess
    import time
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("capture", "recover", "rescue"))
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--ca-file", required=True)
    parser.add_argument("--transport-revision", required=True)
    parser.add_argument("--transport-sha256", required=True)
    arguments = parser.parse_args()
    os.umask(0o077)
    state = Path("/var/lib/wazuh-manager-capture")
    output = Path("/bulk/backups/wazuh")
    storage = LocalStorage(state, output)
    # Admission serializes capture startup with the rescue stop decision.
    # Capture holds it until it owns run.lock; rescue holds it from the intent
    # read through the stop, so a replacement cannot start in that interval.
    admission = None
    if arguments.mode == "capture":
        admission = (storage.state / "admission.lock").open("a")
        fcntl.flock(admission, fcntl.LOCK_EX)
    if arguments.mode == "rescue":
        admission = (storage.state / "admission.lock").open("a")
        fcntl.flock(admission, fcntl.LOCK_EX)
        run_lock = (storage.state / "run.lock").open("a")
        reclaim = False
        stopped = False
        try:
            # The run lock, not the marker, decides whether a capture is live.
            # A free lock recovers any surviving intent even if a recycled
            # marker PID still looks alive; a busy lock means a live capture or
            # export, where the marker only distinguishes a replacement.
            try:
                fcntl.flock(run_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                if storage.read_intent() is None:
                    # Snapshot cleanup is /fast-only and stays under the run
                    # lock; archive staging waits until both controller locks
                    # are released so slow /bulk I/O cannot block admission.
                    storage.cleanup()
                    reclaim = True
                else:
                    cluster = Cluster(arguments.token_file, arguments.ca_file)
                    recover(cluster, storage)
                    storage.cleanup()
                if not reclaim:
                    return
            if not reclaim:
                intent = storage.read_intent()
                if intent is None:
                    return
                boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
                if rescue_is_stale(intent, boot_id, time.monotonic()):
                    marker = storage.read_run_marker()
                    if (marker is not None
                            and marker.get("capture_id") != intent.get("capture_id")
                            and marker_is_live(marker, boot_id)):
                        # A replacement capture owns the unit now; the stale
                        # intent belongs to an invocation that is gone.
                        return
                    subprocess.run(["systemctl", "stop", "wazuh-manager-capture.service"],
                                   check=True, timeout=STOP_TIMEOUT_SECONDS, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    stopped = True
        finally:
            fcntl.flock(admission, fcntl.LOCK_UN)
            admission.close()
            admission = None
            run_lock.close()
        if reclaim:
            reclaim_staging(storage)
            return
        if not stopped:
            return
        # A stop was issued: fall through to the common path, which reacquires
        # the now-free run lock and recovers the interrupted managers.
        # A fresh intent can still need recovery: a stop, restart or deployment
        # after scale-down kills Python before its finally block and does not
        # fail the unit, so OnFailure never runs. The run lock below decides:
        # busy means a live capture, free means an interrupted one.
    with (storage.state / "run.lock").open("a") as run_lock:
        try:
            fcntl.flock(run_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if admission is not None:
                fcntl.flock(admission, fcntl.LOCK_UN)
                admission.close()
                admission = None
            if arguments.mode == "rescue":
                return
            raise
        if admission is not None:
            fcntl.flock(admission, fcntl.LOCK_UN)
            admission.close()
            admission = None
        if arguments.mode == "capture":
            # Written under run.lock so rescue can tell this invocation from a
            # replacement that starts after a stale intent is read.
            storage.write_run_marker()
        try:
            cluster = Cluster(arguments.token_file, arguments.ca_file)
            if arguments.mode != "capture":
                recover(cluster, storage)
                storage.cleanup()
                return
            # A prior capture may have died with the managers scaled down.
            # Restore them before archive I/O, so rescue does not treat this
            # replacement as live while slow transport leaves them down.
            recover(cluster, storage)
            freshness = Path("/var/lib/node-exporter-textfile/wazuh-recovery.prom")
            with (storage.output / "capture.lock").open("a") as bundle_lock:
                lock_with_wait(bundle_lock)
                try:
                    transport = load_transport(state / "transport" / arguments.transport_revision / "wazuh-backup.py",
                                               arguments.transport_sha256)
                    receipt = pipeline(cluster, storage, transport,
                                       lambda value: write_freshness(freshness, value))
                finally:
                    storage.cleanup()
        finally:
            if arguments.mode == "capture":
                storage.clear_run_marker()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Never dump API bodies, tokens, local private paths or archive contents.
        import sys
        print(f"Wazuh capture failed ({type(error).__name__}); inspect private state and recovery unit", file=sys.stderr)
        sys.exit(1)
