"""Check Endeavour and Challenger prompts and preserve Orion's existing applet startup."""
import json
import subprocess

projection = '''host: let c = host.config; h = c.home-manager.users.erik; in {
  daemon = h.dconf.settings."org/blueman/general"."notification-daemon" or false;
  patches = map baseNameOf (host.pkgs.blueman.patches or []);
  enabled = h.services.blueman-applet.enable;
  unit = h.systemd.user.services.blueman-applet or {};
  startup = h.wayland.windowManager.hyprland.settings.on;
  autostart = h.xdg.configFile."autostart/blueman.desktop".text or "";
}'''

def evaluate(host):
    return json.loads(subprocess.check_output([
        "nix", "eval", "--json", f".#nixosConfigurations.{host}",
        "--apply", projection,
    ], text=True))


patch = "blueman-agent-dialogs.patch"
for host in ("endeavour", "challenger"):
    config = evaluate(host)
    assert config["daemon"] is True, f"{host} must route status notices to the desktop"
    assert patch in config["patches"], f"{host} must keep BlueZ confirmation dialogs"
    assert "blueman-applet" not in json.dumps(config["startup"]), "Hyprland must not launch a second applet"
    assert config["enabled"], "Blueman must be managed by the user service"
    unit = config["unit"]
    assert "graphical-session.target" in unit["Install"]["WantedBy"]
    assert "graphical-session.target" in unit["Unit"]["After"]
    assert "graphical-session.target" in unit["Unit"]["PartOf"]
    assert unit["Service"]["Type"] == "dbus"
    assert unit["Service"]["BusName"] == "org.blueman.Applet"
    assert unit["Service"]["Restart"] == "on-failure"
    assert "Hidden=true" in config["autostart"], "XDG must not start a second applet"

orion = evaluate("orion")
assert patch not in orion["patches"], "Orion must retain stock Blueman"
assert orion["enabled"] is False, "Orion must retain its existing applet ownership"
assert any(
    event["_args"][0] == "hyprland.start"
    and 'hl.exec_cmd("blueman-applet")' in event["_args"][1]["expr"]
    for event in orion["startup"]
), "Orion must retain the direct Hyprland applet launch"
print("PASS: Bluetooth dialogs, supervised session and Orion startup")
