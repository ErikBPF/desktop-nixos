"""Open Kepler's tmux sessions for desktop windows and route terminal launches."""

import json
import fcntl
import os
import shlex
from pathlib import Path
import subprocess
import sys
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


def attach(config, session):
    project, _ = next(item for item in sessions(config) if item[1] == session)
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


def recover(config):
    if not os.environ.get("WAYLAND_DISPLAY"):
        raise ValueError("Recovery requires an active Wayland display")
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    with (runtime / "desktop-workspaces.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        recover_windows(config)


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
                        run("hyprctl", "dispatch", "hl.dsp.focus({window = " + json.dumps("address:" + anchor["address"]) + "})")
                        direction = "r" if anchor["size"][0] > anchor["size"][1] else "d"
                        run("hyprctl", "dispatch", "hl.dsp.layout(" + json.dumps("preselect " + direction) + ")")
                run("systemctl", "--user", "start", f"desktop-window-{name}.service")
                for _ in range(100):
                    observed = clients()
                    window = next((client for client in observed if client["class"] == "com.pastelariadev." + name
                                   and client["workspace"]["id"] == workspace), None)
                    if window:
                        opened.append(window["address"])
                        break
                    time.sleep(0.1)
                else:
                    raise RuntimeError(f"Window did not appear: {name}")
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
        if mode == "attach" and len(sys.argv) == 4:
            attach(config, sys.argv[3])
        elif mode == "launch" and len(sys.argv) == 4:
            launch(config, sys.argv[3])
        elif mode == "remote" and len(sys.argv) == 3:
            remote(config)
        elif mode == "recover" and len(sys.argv) == 3:
            recover(config)
        else:
            raise ValueError("Usage: desktop-workspaces attach SESSION | recover | launch shell|nvim|yazi | remote")
    except subprocess.CalledProcessError as error:
        print(f"desktop-workspaces: {' '.join(error.cmd)} failed: {(error.stderr or '').strip()}", file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError, KeyError, IndexError, StopIteration, RuntimeError) as error:
        print(f"desktop-workspaces: {error or 'Unknown session or missing command'}", file=sys.stderr)
        sys.exit(1)
