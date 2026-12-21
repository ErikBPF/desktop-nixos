from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).parents[2]


class SwitchSafetyTests(unittest.TestCase):
    def test_live_switch_preserves_boot_blessing_and_telstar_capture(self):
        boot = (ROOT / "modules/hardware/systemd-boot-counting.nix").read_text()
        bless = boot.split("systemd.services.systemd-bless-boot", 1)[1]
        self.assertIn("restartIfChanged = false;", bless)
        self.assertIn("stopIfChanged = false;", bless)
        self.assertIn("systemd-bless-boot status", bless)

        telstar = (ROOT / "modules/hosts/discovery/telstar-capture.nix").read_text()
        capture = telstar.split("systemd.services.telstar-capture", 1)[1]
        self.assertIn("restartIfChanged = false;", capture)
        self.assertIn("stopIfChanged = false;", capture)

    def test_local_activation_recipes_refuse_a_foreign_host(self):
        guard = subprocess.run(
            ["just", "_host-guard", "not-this-host"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(guard.returncode, 2, guard.stdout + guard.stderr)
        self.assertIn(
            "BLOCKED: not-this-host is not this host", guard.stdout + guard.stderr
        )

        for recipe in ("switch", "boot", "upgrade", "home-switch"):
            result = subprocess.run(
                ["just", "--show", recipe],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            rendered = result.stdout
            self.assertIn(
                "just _host-guard {{ target }}", rendered, recipe
            )
            self.assertLess(
                rendered.index("_host-guard"),
                rendered.index("BUILDERS="),
                recipe,
            )

    def test_klipper_accepts_large_gcode_uploads(self):
        module = (ROOT / "modules/services/klipper-host.nix").read_text()
        self.assertIn('services.nginx.clientMaxBodySize = "1024m";', module)

    def test_voyager_rollback_preflight_is_console_only_and_generation_bound(self):
        result = subprocess.run(
            ["just", "--dry-run", "voyager-rollback-preflight"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        recipe = result.stdout + result.stderr
        for required in (
            'die() { echo "BLOCKED: $*" >&2; exit 2; }',
            'test "$(hostname)" = voyager',
            "test -c /dev/ttyS0",
            "serial-getty@ttyS0.service",
            "sudo -n true",
            "passwd -S erik",
            "system-([1-9][0-9]*)-link",
            'profile="/nix/var/nix/profiles/system-$generation-link"',
            "--switch-generation $generation",
            "&& sudo /nix/var/nix/profiles/system-$generation-link/bin/switch-to-configuration switch",
            "just voyager-rollback-preflight | grep -Fx 'rollback_generation=$generation'",
            "(cd machines && just check-stack voyager offsite)",
            "every required container is running/healthy",
            "Voyager console recovery preflight failed",
        ):
            self.assertIn(required, recipe)
        self.assertNotIn("deploy-rs voyager", recipe)
        self.assertNotIn("systemctl reboot", recipe)

    def test_voyager_profile_identity(self):
        dry = subprocess.run(
            ["just", "--dry-run", "voyager-rollback-preflight"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        recipe = dry.stdout + dry.stderr
        check = recipe.split('die "rollback generation is unavailable"\n', 1)[1].split("printf ", 1)[0]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            current = root / "current"
            current.mkdir()
            for name in ("bin", "kernel", "init"):
                (current / name).touch()
            profile = root / "profile"
            script = check.replace("/run/current-system", str(current)).replace(
                "/nix/var/nix/profiles/system-$generation-link", str(profile)
            )

            def matches():
                return subprocess.run(
                    ["bash", "-euc", "die() { exit 2; }\n" + script]
                ).returncode == 0

            profile.symlink_to(current)
            self.assertTrue(matches())
            profile.unlink()
            profile.mkdir()
            for entry in current.iterdir():
                (profile / entry.name).symlink_to(entry)
            self.assertFalse(matches())
            (profile / "activate-rs").touch()
            (profile / "deploy-rs-activate").touch()
            self.assertTrue(matches())
            (profile / "kernel").unlink()
            (profile / "kernel").touch()
            self.assertFalse(matches())

    def test_voyager_console_login_recovery_uses_only_the_declarative_hash(self):
        result = subprocess.run(
            ["just", "--dry-run", "recover-voyager-console-login"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        recipe = result.stdout + result.stderr
        for required in (
            "set -euo pipefail",
            "sops decrypt --extract",
            '["hashed_password"]',
            "^\\$y\\$",
            "printf 'erik:%s\\n' \"$hash\" | timeout 20 ssh",
            "-o BatchMode=yes -o ConnectTimeout=6",
            'test "$(hostname)" = voyager',
            'die "wrong host"',
            "sudo -n chpasswd -e",
            "passwd -S erik",
            "unset hash",
            "voyager_console_login=password-backed",
        ):
            self.assertIn(required, recipe)
        for forbidden in (
            "set-user-password",
            "nixos-rebuild",
            "deploy-rs",
            "systemctl reboot",
            'echo "$hash"',
        ):
            self.assertNotIn(forbidden, recipe)
        guide = (ROOT / "docs/guides/break-glass.md").read_text()
        self.assertIn("just recover-voyager-console-login", guide)
        self.assertIn("witness an `erik` login", guide)
