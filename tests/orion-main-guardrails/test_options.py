"""Check Orion's merged recovery policy without builds or activation.

Run: python3 -B tests/orion-main-guardrails/test_options.py
"""
import json
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
BASELINE = "db7d86c8dc87cc9faf1691b4ae4c34fdb763883f"
OPTIONS = """c: {
  sysctl = c.boot.kernel.sysctl;
  kernelParams = c.boot.kernelParams;
  wol = {
    inherit (c.systemd.services.orion-wol) enable wantedBy after serviceConfig;
  };
  builder = {
    inherit (c.systemd.services.nix-cache-builder) enable serviceConfig environment;
  };
  cacheTimerEnabled = c.systemd.timers.nix-cache-builder.enable;
  generatedTimerEnabled = c.systemd.units."nix-cache-builder.timer".enable;
  cacheTimer = {
    inherit (c.systemd.timers.nix-cache-builder) wantedBy timerConfig;
  };
  suppressedUnits = c.systemd.suppressedSystemUnits;
  preserved = {
    kernel = c.boot.kernelPackages.kernel.outPath;
    kernelParams = c.boot.kernelParams;
    cacheBuildScript = c.systemd.services.nix-cache-builder.script;
    cacheServing = {
      inherit (c.services.nix-serve) enable bindAddress port secretKeyFile;
      package = c.services.nix-serve.package.outPath;
      wantedBy = c.systemd.services.nix-serve.wantedBy;
    };
    signing = {
      inherit (c.sops.secrets.nix_cache_signing_key) path owner group mode;
      secretKeyFiles = c.nix.settings.secret-key-files or [];
    };
    wol = {
      inherit (c.systemd.services.orion-wol) enable wantedBy after serviceConfig;
    };
    sleepTargets = builtins.mapAttrs (_: target: target.enable) {
      inherit (c.systemd.targets) sleep suspend hibernate hybrid-sleep;
    };
    login = c.services.logind.settings.Login;
    autoUpgrade = {
      inherit (c.system.autoUpgrade) enable flake operation flags allowReboot dates;
    };
  };
}"""


def evaluate(flake):
    return json.loads(subprocess.check_output(
        ["nix", "eval", "--json", flake + "#nixosConfigurations.orion.config",
         "--no-write-lock-file", "--builders", "", "--max-jobs", "0",
         "--option", "allow-import-from-derivation", "false",
         "--option", "substituters",
         "https://cache.nixos.org https://nix-community.cachix.org https://hyprland.cachix.org",
         "--option", "extra-substituters", "", "--apply", OPTIONS],
        cwd=ROOT, text=True,
    ))


class OrionMainGuardrailsOptions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.baseline = evaluate("git+" + ROOT.as_uri() + "?rev=" + BASELINE)
        cls.options = evaluate(".")

    def test_oops_and_detected_cpu_lockups_reboot_after_ten_seconds(self):
        for name, value in {
            "kernel.panic": 10,
            "kernel.panic_on_oops": 1,
            "kernel.watchdog": 1,
            "kernel.nmi_watchdog": 1,
            "kernel.softlockup_panic": 1,
            "kernel.hardlockup_panic": 1,
            "kernel.watchdog_thresh": 30,
        }.items():
            with self.subTest(sysctl=name):
                self.assertEqual(self.options["sysctl"].get(name), value)
        self.assertEqual(
            [p for p in self.options["kernelParams"] if p.startswith("panic=")],
            ["panic=10"],
        )

    def test_existing_wol_sleep_and_main_configuration_are_preserved(self):
        wol = self.options["wol"]
        self.assertTrue(wol["enable"])
        self.assertIn("multi-user.target", wol["wantedBy"])
        self.assertEqual(wol["serviceConfig"]["Type"], "oneshot")
        self.assertTrue(wol["serviceConfig"]["RemainAfterExit"])
        self.assertTrue(wol["serviceConfig"]["ExecStart"].endswith(
            "/bin/ethtool -s enp4s0 wol g"
        ))
        preserved = self.options["preserved"]
        for name, value in self.baseline["preserved"].items():
            if name in {"cacheBuildScript", "cacheServing", "signing"}:
                # Reshaped deliberately (per-host warm; nix-serve-ng unit
                # instead of services.nix-serve); both are asserted explicitly
                # below instead of against the old baseline.
                continue
            with self.subTest(preserved=name):
                self.assertEqual(preserved[name], value)
        for name, enabled in preserved["sleepTargets"].items():
            with self.subTest(target=name):
                self.assertFalse(enabled)
        for name in ("IdleAction", "HandleSuspendKey", "HandleHibernateKey",
                     "HandleLidSwitch", "HandleLidSwitchExternalPower"):
            with self.subTest(logind=name):
                self.assertEqual(preserved["login"][name], "ignore")

    def test_cache_warm_builds_one_host_per_invocation(self):
        script = self.options["preserved"]["cacheBuildScript"]
        self.assertIn(
            "for host in apollo archinaut discovery kepler orion pathfinder "
            "telstar vanguard voyager; do",
            script,
        )
        self.assertIn('timeout 2100 nix build "${output[@]}" --keep-going', script)
        self.assertIn('failed+=("$host")', script)
        self.assertIn("exit 1", script)

    def test_binary_cache_is_served_by_nix_serve_ng_at_boot(self):
        serving = self.options["preserved"]["cacheServing"]
        self.assertTrue(serving["enable"])
        self.assertIn("multi-user.target", serving["wantedBy"])
        self.assertEqual(serving["bindAddress"], "0.0.0.0")
        self.assertEqual(serving["port"], 5000)
        self.assertIn("nix-serve-ng", serving["package"])
        self.assertIn("nix_cache_signing_key", serving["secretKeyFile"])

    def test_ssh_serve_builds_sign_local_outputs(self):
        signing = self.options["preserved"]["signing"]
        self.assertEqual(signing["owner"], "root")
        self.assertEqual(signing["group"], "root")
        self.assertEqual(signing["mode"], "0400")
        self.assertIn(signing["path"], signing["secretKeyFiles"])

    def test_cache_build_has_native_resource_and_cancellation_bounds(self):
        builder = self.options["builder"]
        self.assertTrue(builder["enable"])
        self.assertEqual(builder["serviceConfig"]["Type"], "oneshot")
        for name, value in {
            "CPUQuota": "2100%",
            "MemoryHigh": "56G",
            "MemoryMax": "72G",
            "Nice": 10,
            "TimeoutStartSec": "359min",
            "TimeoutStopSec": "1min",
            "KillMode": "control-group",
            "SendSIGKILL": True,
        }.items():
            with self.subTest(property=name):
                self.assertEqual(builder["serviceConfig"].get(name), value)
        settings = builder["environment"].get("NIX_CONFIG", "").splitlines()
        for name, expected in (("max-jobs", "2"), ("cores", "6")):
            with self.subTest(nix_setting=name):
                values = [line.split("=", 1)[1].strip() for line in settings
                          if "=" in line and line.split("=", 1)[0].strip() == name]
                self.assertTrue(values)
                self.assertEqual(set(values), {expected})

    def test_scheduled_and_catch_up_builds_are_restored(self):
        self.assertNotIn("nix-cache-builder.timer", self.options["suppressedUnits"])
        with self.subTest(timer="configured"):
            self.assertTrue(self.options["cacheTimerEnabled"])
        with self.subTest(timer="generated"):
            self.assertTrue(self.options["generatedTimerEnabled"])
        timer = self.options["cacheTimer"]
        self.assertIn("timers.target", timer["wantedBy"])
        self.assertEqual(timer["timerConfig"]["OnCalendar"], "22:00")
        self.assertTrue(timer["timerConfig"]["Persistent"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(OrionMainGuardrailsOptions)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.testsRun and result.wasSuccessful():
        print("ORION_MAIN_GUARDRAILS_OK")
    else:
        raise SystemExit(1)
