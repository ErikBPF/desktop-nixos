"""Recover Kepler or explicit local desktop sessions and route terminal launches."""

import json
import fcntl
import os
import shlex
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def run(*argv):
    return subprocess.run(argv, check=True, text=True, capture_output=True)


def sessions(config):
    for project in config["projects"]:
        for index in range(1, project["count"] + 1):
            yield project, f"{project['prefix']}{index}"


def remote_command(project, session):
    directory = project["remoteDirectory"]
    return (
        # Desktop login can race Kepler's boot restore, and an early login can
        # still see the seeding job queued as inactive. Wait through inactive
        # and activating, fail promptly on failed, then only ever use the
        # managed server (tmux -N never starts a competing one). The directory
        # check runs after readiness because /fast may not be mounted yet.
        'state=$(systemctl is-active kepler-tmux-defaults 2>/dev/null || true); '
        'waited=0; '
        'while { [ "$state" = inactive ] || [ "$state" = activating ]; } && [ "$waited" -lt 240 ]; do '
        'sleep 0.5; waited=$((waited + 1)); '
        'state=$(systemctl is-active kepler-tmux-defaults 2>/dev/null || true); done; '
        'if [ "$state" != active ]; then '
        'echo "Kepler tmux defaults are not ready: $state" >&2; exit 1; fi; '
        f"directory={shlex.quote(directory)}; "
        'if [ ! -d "$directory" ]; then '
        'echo "Kepler project directory is unavailable: $directory" >&2; exit 1; fi; '
        # Start is a no-op for an active unit and blocks for a start already in
        # progress, so restore always finishes before the first attach.
        'if ! systemctl --user start kepler-tmux.service; then '
        'echo "Kepler tmux server did not start" >&2; exit 1; fi; '
        'if ! tmux -N list-sessions >/dev/null 2>&1; then '
        'echo "Kepler tmux server is unavailable" >&2; exit 1; fi; '
        f'exec tmux -N new-session -A -s {shlex.quote(session)} -c "$directory"'
    )


def git(*args):
    # Ignore caller repository settings, credentials, hooks and URL rewrites.
    env = dict(PATH=os.environ["PATH"], HOME=os.environ["HOME"], GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL="/dev/null", GIT_ALLOW_PROTOCOL="file", GIT_NO_LAZY_FETCH="1")
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                           "-c", "core.hooksPath=/dev/null", *args], env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def checkout_head(directory):
    metadata = directory / ".git"
    if (directory.resolve() == directory and metadata.is_dir() and not metadata.is_symlink()
            and not (metadata / "commondir").exists()
            and not (metadata / "objects").is_symlink()
            and not (metadata / "objects/info/alternates").exists()):
        try:
            root, head = git("-C", directory, "rev-parse", "--show-toplevel", "--verify", "HEAD^{commit}").splitlines()
            if root == str(directory):
                return head
        except subprocess.CalledProcessError:
            pass
    raise ValueError(f"Independent local Git checkout required: {directory}")


def publish_checkout(tmp, target):
    # Linux renameat2 publishes the whole checkout or leaves both paths untouched.
    import ctypes

    AT_FDCWD, RENAME_NOREPLACE = -100, 1
    renameat2 = ctypes.CDLL(None, use_errno=True).renameat2
    if renameat2(AT_FDCWD, os.fsencode(tmp), AT_FDCWD, os.fsencode(target), RENAME_NOREPLACE):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), target)


def seed_checkout(source, target):
    if target.resolve() != target or source != Path.home() / "Documents" / target.relative_to(Path.home() / "Projects"):
        raise ValueError(f"Expected matching Documents and Projects paths for {target}")
    head = checkout_head(source)
    detached = git("-C", source, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
    if git("-C", source, "status", "--porcelain", "--untracked-files=normal"):
        print(f"{source} has uncommitted changes. Only committed files will be copied.", file=sys.stderr)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        git("clone", "--no-local", "--single-branch", "--no-tags", "--", source, tmp)
        # Git guesses a branch when a detached HEAD coincides with its tip.
        if detached:
            git("-C", tmp, "checkout", "--detach", "HEAD")
        # Git 2.56 can leave a dangling origin/HEAD after removing the remote.
        git("-C", tmp, "remote", "set-head", "origin", "--delete")
        git("-C", tmp, "remote", "remove", "origin")
        if checkout_head(Path(tmp)) != head:
            raise ValueError(f"Source revision changed during preparation: {source}")
        publish_checkout(tmp, target)
    print(f"Created {target} without a remote.")


def check_local(config, prepare):
    failed = False
    for project in config["projects"]:
        target = Path(project["localDirectory"])
        try:
            if prepare and not target.exists() and not target.is_symlink():
                seed_checkout(Path(project["directory"]), target)
            head = checkout_head(target)
            branch = git("-C", target, "rev-parse", "--abbrev-ref", "HEAD")
            state = "dirty" if git("-C", target, "status", "--porcelain", "--untracked-files=normal") else "clean"
            print(target, "detached" if branch == "HEAD" else branch, head[:12], state)
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            print(f"{target}: {error}", file=sys.stderr)
            failed = True
    return int(failed)


def attach(config, session, local=False):
    project, _ = next(item for item in sessions(config) if item[1] == session)
    if local:
        checkout_head(Path(project["localDirectory"]))
        sock = str(Path(os.environ["XDG_RUNTIME_DIR"]) / "desktop-local.sock")
        return os.execvp("tmux", ["tmux", "-N", "-S", sock, "new-session", "-A", "-s", session,
                                  "-c", project["localDirectory"]])
    os.execvp("ssh", ["ssh", "-t", "kepler", remote_command(project, session)])


def active_project(config):
    workspace = json.loads(run("hyprctl", "-j", "activeworkspace").stdout)["id"]
    return next((project for project in config["projects"] if workspace in project["workspaces"]), None)


def remote(config):
    project = active_project(config) if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else None
    directory = project["remoteDirectory"] if project else config["remoteHome"]
    os.execvp("ssh", ["ssh", "-t", "kepler", shlex.join(["tmux-resume", directory])])


def launch(config, app):
    if app not in ("shell", "nvim", "yazi"):
        raise ValueError(f"Unknown terminal application: {app}")
    project = active_project(config)
    command = ["ghostty", "+new-window"]
    if project:
        directory = project["directory"]
        if not Path(directory).is_dir():
            raise FileNotFoundError(f"Project directory is unavailable: {directory}")
        command.append("--working-directory=" + directory)
    if app == "nvim":
        command.extend(["-e", "nvim"])
    elif app == "yazi":
        command.extend(["-e", "yazi", project["directory"]] if project else ["-e", "yazi-resume"])
    run(*command)


def wait_for_window(clients, workspace, name):
    # Subscribe before checking clients so a fast map cannot slip past the wait.
    with socket.socket(socket.AF_UNIX) as events:
        events.settimeout(0.5)
        try:
            events.connect(f"{os.environ['XDG_RUNTIME_DIR']}/hypr/{os.environ['HYPRLAND_INSTANCE_SIGNATURE']}/.socket2.sock")
            connected = True
        except (KeyError, OSError):
            connected = False
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            observed = clients()
            for client in observed:
                if client["class"] == "com.pastelariadev." + name and client["workspace"]["id"] == workspace:
                    return observed, client["address"]
            if connected:
                try:
                    connected = bool(events.recv(8192))
                except TimeoutError:
                    pass
                except OSError:
                    connected = False
            else:
                time.sleep(0.1)
    raise RuntimeError(f"Window did not appear: {name}")


def recover(config, local=False):
    if not os.environ.get("WAYLAND_DISPLAY"):
        raise ValueError("Recovery requires an active Wayland display")
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    with (runtime / "desktop-workspaces.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if local:
                raise RuntimeError("Recovery in progress. Retry Super+Ctrl+R when it finishes.") from None
            return
        # Type=exec snapshots this file for newly started windows only. Clear
        # any interrupted run after acquiring the lock, never in a contender.
        lock.truncate(0)
        if local:
            for project in config["projects"]:
                checkout_head(Path(project["localDirectory"]))
            run("systemctl", "--user", "start", "desktop-local-tmux.service")
            lock.write("DESKTOP_WORKSPACE_MODE=local\n")
            lock.flush()
        try:
            recover_windows(config)
        finally:
            lock.truncate(0)


def recover_windows(config):
    display_variables = ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP",
                         "HYPRLAND_INSTANCE_SIGNATURE", "GTK_THEME", "ADW_DEBUG_COLOR_SCHEME")
    run("systemctl", "--user", "import-environment", *(name for name in display_variables if name in os.environ))
    def clients():
        return json.loads(run("hyprctl", "-j", "clients").stdout)

    initial = clients()
    occupied = {client["workspace"]["id"] for client in initial}
    existing_classes = {client["class"] for client in initial}
    groups = []
    existing = []
    for project in config["projects"]:
        names = [name for item, name in sessions(config) if item is project]
        if project["workspace"] in occupied or any("com.pastelariadev." + name in existing_classes for name in names):
            existing.extend(names)
        else:
            groups.append((project["workspace"], names))
    original = json.loads(run("hyprctl", "-j", "activewindow").stdout) if groups else {}
    original_workspace = json.loads(run("hyprctl", "-j", "activeworkspace").stdout)["id"] if groups else None
    try:
        for workspace, names in groups:
            run("hyprctl", "dispatch", f"hl.dsp.focus({{workspace = {workspace}}})")
            opened = []
            observed = initial
            for name in names:
                if opened:
                    tiled = [client for client in observed if client["address"] in opened and not client.get("floating")]
                    if tiled:
                        anchor = max(tiled, key=lambda client: client["size"][0] * client["size"][1])
                        direction = "r" if anchor["size"][0] > anchor["size"][1] else "d"
                        address = json.dumps("address:" + anchor["address"])
                        run("hyprctl", "--batch", f'dispatch hl.dsp.focus({{window = {address}}}); '
                                                  f'dispatch hl.dsp.layout("preselect {direction}")')
                run("systemctl", "--user", "start", f"desktop-window-{name}.service")
                observed, address = wait_for_window(clients, workspace, name)
                opened.append(address)
        if existing:
            run("systemctl", "--user", "start", *(f"desktop-window-{name}.service" for name in existing))
    finally:
        if groups:
            run("hyprctl", "dispatch", 'hl.dsp.layout("preselect none")')
            if original.get("address"):
                run("hyprctl", "dispatch", "hl.dsp.focus({window = " + json.dumps("address:" + original["address"]) + "})")
            else:
                run("hyprctl", "dispatch", f"hl.dsp.focus({{workspace = {original_workspace}}})")


if __name__ == "__main__":
    try:
        config = json.loads(Path(sys.argv[1]).read_text())
        mode = sys.argv[2]
        if mode == "attach" and len(sys.argv) >= 4 and sys.argv[4:] in ([], ["local"]):
            attach(config, sys.argv[3], local=bool(sys.argv[4:]))
        elif mode == "launch" and len(sys.argv) == 4:
            launch(config, sys.argv[3])
        elif mode == "remote" and len(sys.argv) == 3:
            remote(config)
        elif mode in ("check-local", "prepare-local") and len(sys.argv) == 3:
            sys.exit(check_local(config, prepare=mode == "prepare-local"))
        elif mode in ("recover", "recover-local") and len(sys.argv) == 3:
            recover(config, local=mode == "recover-local")
        else:
            raise ValueError("Usage: desktop-workspaces attach SESSION | recover | recover-local | check-local | prepare-local | launch shell|nvim|yazi | remote")
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError, IndexError, StopIteration, RuntimeError) as error:
        message = str(error) or "Unknown session or missing command"
        if isinstance(error, subprocess.CalledProcessError):
            message = f"{' '.join(error.cmd)} failed: {(error.stderr or '').strip()}"
        print(f"desktop-workspaces: {message}", file=sys.stderr)
        if sys.argv[2:3] == ["recover-local"]:
            subprocess.run(["notify-send", "Local desktop recovery failed", message], check=False)
        sys.exit(1)
