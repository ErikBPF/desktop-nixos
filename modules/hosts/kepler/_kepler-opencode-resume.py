"""Resume OpenCode sessions in restored Kepler tmux panes by pane title.

tmux-resurrect restores pane titles but not the OpenCode process. This helper
runs after the resurrect restore and maps an "OC | <title>" pane title back to
exactly one backend session. The pane is respawned through the workspace
launcher (ol for homelab, ow for dataplatform) with --session <id>.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import getpass
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

SHELL_COMMANDS = frozenset({"zsh", "bash", "sh"})
TITLE_PREFIX = "OC | "
ELLIPSES = ("\u2026", "...")
MIN_PREFIX = 12
GENERIC_TITLES = frozenset({"OpenCode"})
MANAGED_SESSION = re.compile(r"^[lw](?:10|[1-9])$")
PANE_FORMAT = "#{session_name}:#{window_index}.#{pane_index}\t#{pane_id}\t#{pane_current_command}\t#{pane_title}\t#{pane_current_path}"
SESSION_LIMIT = 1000
TMUX_BIN = os.environ.get("KEPLER_TMUX", "tmux")
QUERY_TIMEOUT = 10
WAIT_SECONDS = 10


@dataclass(frozen=True)
class Backend:
    key: str
    launcher: str
    port: int
    directory: str
    session_prefix: str


def default_backends():
    user = getpass.getuser()
    root = f"/fast/compute/{user}/Documents"
    return (
        Backend("homelab", "ol", 4096, f"{root}/erik/homelab", "l"),
        Backend("dataplatform", "ow", 4097, f"{root}/nstech/dataplatform", "w"),
    )


def tmux(*arguments):
    return subprocess.run([TMUX_BIN, *arguments], capture_output=True, text=True)


def parse_panes(listing):
    """Split `tmux list-panes` output into target, pane id, command, title and path."""
    panes = []
    for line in listing.splitlines():
        fields = line.split("\t", 4)
        if len(fields) != 5:
            continue
        target, pane_id, command, title, path = fields
        panes.append(
            {
                "target": target,
                "pane_id": pane_id,
                "command": command.strip(),
                "session": target.split(":", 1)[0],
                "title": title,
                "path": path,
            }
        )
    return panes


def pane_session_title(pane_title):
    """Return the OpenCode session title embedded in a pane title, if any."""
    if not pane_title.startswith(TITLE_PREFIX):
        return None
    title = pane_title[len(TITLE_PREFIX) :].strip()
    if not title or title in GENERIC_TITLES:
        return None
    return title


def shell_command():
    """Return the interactive shell used after the launcher exits."""
    return os.environ.get("KEPLER_SHELL") or os.environ.get("SHELL") or "zsh"


def _or_format(terms):
    expression = terms[-1]
    for term in reversed(terms[:-1]):
        expression = f"#{{||:{term},{expression}}}"
    return expression


def _and_format(terms):
    expression = terms[-1]
    for term in reversed(terms[:-1]):
        expression = f"#{{&&:{term},{expression}}}"
    return expression


def pane_guard():
    """Format condition evaluated by tmux immediately before respawn."""
    shells = _or_format(
        [
            f"#{{==:#{{pane_current_command}},{command}}}"
            for command in sorted(SHELL_COMMANDS)
        ]
    )
    return _and_format(
        [
            "#{==:#{session_name},#{@opencode_session}}",
            "#{==:#{session_attached},0}",
            shells,
            "#{==:#{pane_title},#{@opencode_title}}",
        ]
    )


def strip_ellipsis(title):
    for marker in ELLIPSES:
        if title.endswith(marker):
            return title[: -len(marker)].rstrip()
    return None


def match_session(title, sessions, saturated=False):
    """Return the single session whose title matches, or None when ambiguous.

    A saturated result window cannot prove the original session is present.
    Refuse to guess rather than resume a newer conversation with the same
    title or truncated prefix.
    """
    if saturated:
        return None
    stem = strip_ellipsis(title)
    if stem is not None:
        if len(stem) < MIN_PREFIX:
            return None
        candidates = [
            session
            for session in sessions
            if str(session.get("title", "")).startswith(stem)
        ]
        if len(candidates) == 1:
            return candidates[0]
        return None
    exact = [session for session in sessions if session.get("title") == title]
    if len(exact) == 1:
        return exact[0]
    return None


def backend_sessions(backend, run=subprocess.run, timeout=QUERY_TIMEOUT):
    """Query one backend. Returns (sessions, error, saturated)."""
    password_file = (
        Path.home()
        / ".local/state/opencode-v2-backends"
        / backend.key
        / "server-password"
    )
    try:
        password = password_file.read_text(encoding="utf-8").strip()
    except OSError as error:
        return None, f"{backend.key}: cannot read password file: {error.strerror}", False

    opencode = shutil.which("opencode")
    if opencode is None:
        return None, f"{backend.key}: opencode is not on PATH", False

    command = [
        opencode,
        "--server",
        f"http://127.0.0.1:{backend.port}",
        "session",
        "list",
        "--format",
        "json",
        "-n",
        str(SESSION_LIMIT),
    ]
    environment = os.environ.copy()
    environment["OPENCODE_PASSWORD"] = password
    try:
        result = run(
            command,
            cwd=backend.directory,
            env=environment,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, f"{backend.key}: session list failed: {error}", False

    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        reason = detail[0] if detail else f"exit {result.returncode}"
        return None, f"{backend.key}: session list failed: {reason}", False
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None, f"{backend.key}: session list is not JSON", False
    if not isinstance(data, list):
        return None, f"{backend.key}: session list is not a JSON array", False

    sessions = []
    for session in data:
        if not isinstance(session, dict) or not session.get("id"):
            continue
        title = session.get("title")
        sessions.append(
            {
                "id": session["id"],
                "title": title if isinstance(title, str) else "",
            }
        )
    return sessions, None, len(data) >= SESSION_LIMIT


def load_sessions(backend, loader, deadline, sleep, monotonic, stream):
    """Query a backend, retrying while it is still starting at boot.

    The shared deadline bounds every attempt, including the subprocess timeout.
    """
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0:
            print(
                f"opencode-resume: {backend.key}: session list deadline exceeded",
                file=stream,
            )
            return [], False
        sessions, error, saturated = loader(
            backend, timeout=min(QUERY_TIMEOUT, remaining)
        )
        if error is None:
            return sessions or [], saturated
        if monotonic() >= deadline:
            print(f"opencode-resume: {error}", file=stream)
            return [], False
        sleep(min(1, max(0.0, deadline - monotonic())))


def resume(
    backends=None,
    tmux_run=tmux,
    session_loader=backend_sessions,
    dry_run=False,
    stream=sys.stderr,
    wait_seconds=WAIT_SECONDS,
    sleep=time.sleep,
    monotonic=time.monotonic,
):
    """Respawn matching shell panes. Returns the number of panes respawned."""
    backends = default_backends() if backends is None else backends
    listing = tmux_run("list-panes", "-a", "-F", PANE_FORMAT)
    if listing.returncode != 0:
        return 0

    candidates = []
    for pane in parse_panes(listing.stdout):
        if not MANAGED_SESSION.fullmatch(pane["session"]):
            continue
        backend = next(
            (
                candidate
                for candidate in backends
                if pane["session"].startswith(candidate.session_prefix)
            ),
            None,
        )
        if backend is None or pane["command"] not in SHELL_COMMANDS:
            continue
        title = pane_session_title(pane["title"])
        if title is None:
            continue
        candidates.append((pane, backend, title))

    needed = {backend.key for _, backend, _ in candidates}
    needed_backends = [backend for backend in backends if backend.key in needed]
    sessions_by_backend = {}
    deadline = monotonic() + wait_seconds
    if needed_backends:
        with ThreadPoolExecutor(max_workers=len(needed_backends)) as executor:
            futures = {
                executor.submit(
                    load_sessions,
                    backend,
                    session_loader,
                    deadline,
                    sleep,
                    monotonic,
                    stream,
                ): backend
                for backend in needed_backends
            }
            for future, backend in futures.items():
                try:
                    sessions, saturated = future.result()
                except Exception as error:
                    print(
                        f"opencode-resume: {backend.key}: session query failed: {error}",
                        file=stream,
                    )
                    sessions, saturated = [], False
                sessions_by_backend[backend.key] = (sessions, saturated)
                if saturated:
                    print(
                        f"opencode-resume: {backend.key}: session list saturated at {SESSION_LIMIT}; not resuming",
                        file=stream,
                    )

    resumed = 0
    for pane, backend, title in candidates:
        sessions, saturated = sessions_by_backend[backend.key]
        session = match_session(title, sessions, saturated)
        if session is None:
            print(
                f"opencode-resume: skipped {pane['target']}: no unique session for title {title!r}",
                file=stream,
            )
            continue

        command = (
            f"{backend.launcher} --session {shlex.quote(session['id'])}"
            f"; exec {shlex.quote(shell_command())}"
        )
        if dry_run:
            print(f"opencode-resume: would respawn {pane['target']}: {command}", file=stream)
            continue
        # The pane may have changed while the backends were queried. Recheck
        # the stable pane id immediately before killing its shell.
        current = tmux_run(
            "display-message",
            "-p",
            "-t",
            pane["pane_id"],
            "-F",
            "#{session_name}\t#{session_attached}\t#{pane_current_command}\t#{pane_title}\t#{pane_current_path}",
        )
        if current.returncode != 0:
            print(
                f"opencode-resume: skipped {pane['target']}: pane is gone",
                file=stream,
            )
            continue
        fields = current.stdout.rstrip("\n").split("\t", 4)
        if len(fields) != 5:
            print(
                f"opencode-resume: skipped {pane['target']}: pane state is unreadable",
                file=stream,
            )
            continue
        session_now, attached, command_now, title_now, path_now = fields
        if (
            not MANAGED_SESSION.fullmatch(session_now)
            or session_now != pane["session"]
            or attached != "0"
            or command_now not in SHELL_COMMANDS
            or title_now != pane["title"]
            or path_now != pane["path"]
        ):
            print(
                f"opencode-resume: skipped {pane['target']}: pane changed while waiting",
                file=stream,
            )
            continue
        session_option = tmux_run(
            "set-option",
            "-p",
            "-t",
            pane["pane_id"],
            "@opencode_session",
            pane["session"],
        )
        title_option = tmux_run(
            "set-option",
            "-p",
            "-t",
            pane["pane_id"],
            "@opencode_title",
            pane["title"],
        )
        if session_option.returncode != 0 or title_option.returncode != 0:
            print(
                f"opencode-resume: skipped {pane['target']}: cannot pin pane state",
                file=stream,
            )
            continue
        directory = (
            pane["path"]
            if pane["path"] and os.path.isdir(pane["path"])
            else backend.directory
        )
        respawn = shlex.join(
            [
                "respawn-pane",
                "-k",
                "-t",
                pane["pane_id"],
                "-c",
                directory,
                command,
            ]
        )
        result = tmux_run(
            "if-shell",
            "-F",
            "-t",
            pane["pane_id"],
            pane_guard(),
            respawn,
        )
        if result.returncode != 0:
            print(
                f"opencode-resume: respawn failed {pane['target']}: {result.stderr.strip()}",
                file=stream,
            )
            continue
        resumed += 1

    if resumed:
        print(f"opencode-resume: resumed {resumed} pane(s)", file=stream)
    return resumed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    arguments = parser.parse_args(argv)
    resume(dry_run=arguments.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
