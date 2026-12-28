#!/usr/bin/env python3
"""Refresh one explicitly supported Harbor bootstrap SecretID."""

import datetime as dt
import fcntl
import json
import os
import stat
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

import yaml

ROLE = "svc-homelab-iac-openbao-harbor-fleet-readers-publisher"
URL = "https://openbao.homelab.pastelariadev.com/v1/auth/approle/role/" + ROLE
ROLE_KEY = '["homelab_iac"]["openbao_harbor_fleet_readers_publisher_role_id"]'
SECRET_KEY = '["homelab_iac"]["openbao_harbor_fleet_readers_publisher_secret_id"]'
STORE = Path(__file__).resolve().parents[1] / "secrets/sops/secrets.yaml"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, url):
        raise ValueError("Credential-bearing redirects are forbidden")


def sops(*arguments, payload=None):
    result = subprocess.run(
        ["sops", *arguments],
        input=payload or b"",
        capture_output=True,
        timeout=30,
        check=False,
    )
    if result.returncode:
        raise ValueError("Sops operation failed")
    return result.stdout


def literal(value):
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= 4096
        or value != value.strip()
        or "\n" in value
        or "\r" in value
    ):
        raise ValueError("Invalid credential literal")
    return value


def extract(key, store=STORE):
    return literal(sops("--decrypt", "--extract", key, str(store)).decode("utf-8"))


READERS = {
    **{
        f"{host}-reader": (
            f"svc-desktop-nixos-{host}-erik-reader",
            f"openbao_erik_reader_{host}",
        )
        for host in ("kepler", "endeavour")
    },
    **{
        f"harbor-{host}": (
            f"svc-desktop-nixos-{host}-harbor-reader",
            f"openbao_harbor_reader_{host}",
        )
        for host in ("discovery", "kepler", "endeavour", "challenger")
    },
}


def reserve(alias, directory):
    """Claim one role across local checkouts before either issuance path."""
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = directory.lstat()
    if (
        alias not in READERS
        or info.st_uid != os.geteuid()
        or info.st_mode != stat.S_IFDIR | 0o700
    ):
        raise ValueError("Invalid writer state")

    # O_EXCL survives crashes and concurrent invocations across local checkouts.
    hold = directory / (alias + ".pending")
    with hold.open("x") as receipt:
        receipt.write(dt.datetime.now(dt.timezone.utc).isoformat() + "\n")
        receipt.flush()
        os.fsync(receipt.fileno())
    # First use may create .local, state and the private receipt directory.
    # Persist their entries up to the pre-existing writer home before POST.
    for parent in (directory, *directory.parents):
        fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        if parent == Path.home():
            break


def prepare(alias, old, request, save, directory):
    """One durable attempt per role. Only operator reconciliation clears the hold."""

    def expiry(value):
        data = request("/secret-id/lookup", {"secret_id": value})["data"]
        expected = 7776000 if alias.startswith("harbor-") else 2592000
        if data["secret_id_ttl"] != expected or data["secret_id_num_uses"] != 0:
            raise ValueError("Unexpected role limits")
        return dt.datetime.fromisoformat(data["expiration_time"])

    deadline = expiry(old)

    def require_overlap():
        remaining = deadline - dt.datetime.now(dt.timezone.utc)
        if not dt.timedelta(days=1) < remaining <= dt.timedelta(days=10):
            raise ValueError("Outside overlap window")

    require_overlap()
    reserve(alias, directory)
    require_overlap()
    replacement = literal(request("/secret-id", {})["data"]["secret_id"])
    if replacement == old or expiry(replacement) <= dt.datetime.now(
        dt.timezone.utc
    ) + dt.timedelta(days=10):
        raise ValueError("Unexpected replacement")
    require_overlap()
    save(replacement)


def main():
    args = sys.argv[1:]
    reader = args == ["--discovery-reader", "--exclusive-secret-store"]
    pilot = (
        len(args) == 3
        and args[0] == "--prepare"
        and args[1] in READERS
        and args[2] == "--exclusive-secret-store"
    )
    if args != ["--exclusive-secret-store"] and not reader and not pilot:
        print(
            "Requires --exclusive-secret-store with an approved mode", file=sys.stderr
        )
        return 64
    if pilot or reader:
        alias = args[1] if pilot else "harbor-discovery"
        role, prefix = READERS[alias]
        role_key = f'["{prefix}_role_id"]'
        secret_key = f'["{prefix}_secret_id"]'
        url = URL.replace(ROLE, role)
    else:
        role_key, secret_key, url = ROLE_KEY, SECRET_KEY, URL
    os.umask(0o077)
    staged = None
    lock_fd = None
    issuance_attempted = False
    try:
        if not STORE.is_file() or STORE.is_symlink():
            raise ValueError("Sops store missing or symlinked")
        # All writers must honor this stable side lock; never unlink its inode.
        lock_fd = os.open(
            STORE.with_name(".secrets.yaml.harbor-publisher.lock"),
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if b"--value-stdin" not in sops("set", "--help"):
            raise ValueError("Sops stdin capture unsupported")
        original = STORE.read_bytes()  # Encrypted bytes only.
        # Sops emits raw scalars even with JSON output, erasing scalar types.
        # Owner-declared type only: Sops MAC does not authenticate this marker.
        fields = yaml.safe_load(original)
        target = (
            fields[prefix + "_secret_id"]
            if (pilot or reader)
            else fields["homelab_iac"][
                "openbao_harbor_fleet_readers_publisher_secret_id"
            ]
        )
        if (
            not isinstance(target, str)
            or not target.startswith("ENC[AES256_GCM,")
            or not target.endswith(",type:str]")
        ):
            raise ValueError("Existing SecretID must be an encrypted string")
        directory = Path.home() / ".local/state/openbao-reader-rotation"
        if reader or pilot:
            if (directory / (alias + ".pending")).exists():
                raise ValueError("Unresolved issuance")
        existing = extract(secret_key)
        if pilot and sys.stdin.isatty():
            raise ValueError("Supply a scoped credential by pipe")
        token = (
            literal(sys.stdin.readline(4097).rstrip("\n"))
            if pilot
            else extract('["vault_root_token"]')
        )
        role_id = extract(role_key)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context),
            NoRedirect(),
            urllib.request.ProxyHandler({}),
        )

        def request(path, payload=None):
            data = json.dumps(payload).encode() if payload is not None else None
            req = urllib.request.Request(
                url + path,
                data=data,
                headers={"X-Vault-Token": token, "Content-Type": "application/json"},
            )
            try:
                with opener.open(req, timeout=20) as response:
                    return json.loads(response.read())
            except urllib.error.HTTPError as error:
                error.close()
                raise ValueError("Vault request failed") from None

        if literal(request("/role-id")["data"]["role_id"]) != role_id:
            raise ValueError("Stored RoleID does not match exact controller")
        fd, name = tempfile.mkstemp(
            prefix=".harbor-fleet-publisher-", suffix=".yaml", dir=STORE.parent
        )
        os.close(fd)
        staged = Path(name)
        staged.write_bytes(original)

        def save(secret_id):
            sops(
                "set",
                "--value-stdin",
                str(staged),
                secret_key,
                payload=json.dumps(secret_id).encode(),
            )
            if (
                extract(secret_key, staged) != secret_id
                or STORE.read_bytes() != original
            ):
                raise ValueError(
                    "Capture verification failed or store changed concurrently"
                )
            if pilot:
                changed = yaml.safe_load(staged.read_bytes())
                field = prefix + "_secret_id"
                if not isinstance(changed[field], str) or not changed[field].startswith(
                    "ENC[AES256_GCM,"
                ):
                    raise ValueError("Unencrypted result")
                changed[field] = fields[field]
                for key in ("mac", "lastmodified"):
                    if key in fields["sops"]:
                        changed["sops"][key] = fields["sops"][key]
                if changed != fields:
                    raise ValueError("Unrelated store changes")
            staged.chmod(0o600)
            os.replace(staged, STORE)

        if pilot:

            def guarded_request(path, payload=None):
                nonlocal issuance_attempted
                if path == "/secret-id":
                    issuance_attempted = True
                return request(path, payload)

            prepare(alias, existing, guarded_request, save, directory)
            print(
                "Encrypted candidate prepared. Hold remains until operator reconciliation."
            )
            return 0
        if reader:
            reserve(alias, directory)
        issuance_attempted = True
        save(literal(request("/secret-id", {})["data"]["secret_id"]))
        if reader:
            print(
                "Discovery Harbor reader SecretID captured into encrypted Sops; other identities unchanged"
            )
        else:
            print(
                "Harbor fleet-publisher SecretID captured into encrypted Sops; RoleID and readers unchanged"
            )
        return 0
    except (Exception, KeyboardInterrupt):  # noqa: BLE001 - Never expose credential-bearing exception text.
        if issuance_attempted:
            print(
                "STOP: SecretID issuance may have occurred; capture incomplete; do not rerun",
                file=sys.stderr,
            )
        else:
            print(
                "STOP: controller bootstrap preflight failed; no SecretID issuance attempted",
                file=sys.stderr,
            )
        return 1
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
        if lock_fd is not None:
            os.close(lock_fd)


if __name__ == "__main__":
    sys.exit(main())
