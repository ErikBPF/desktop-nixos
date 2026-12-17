"""Behavior of the Syncthing retirement cleanup and deploy verification."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/retire-syncthing-stignore.sh"
HASH = "0123456789abcdfghijklmnpqrsvwxyz"


class RetireSyncthingIgnoreLinks(unittest.TestCase):
    def make_legacy_link(self, path: Path, target: str) -> None:
        path.symlink_to(target)
        result = subprocess.run(
            ["sudo", "-n", "chown", "-h", "0:0", str(path)],
            capture_output=True,
        )
        if result.returncode != 0:
            path.unlink()
            self.skipTest("requires passwordless sudo for root-owned symlink fixtures")

    def test_only_expected_managed_symlinks_are_removed_and_rerun_is_safe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            managed = [
                ("apollo/Documents/.stignore", "syncthing-apollo-ignore"),
                ("orion/Documents/.stignore", "syncthing-orion-ignore"),
                ("orion/Downloads/.stignore", "stignore"),
                ("orion/.kube/.stignore", "stignore"),
                ("orion/tofu-state-backup/.stignore", "stignore-sync-all"),
            ]
            pairs: list[str] = []
            for relative, expected in managed:
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                self.make_legacy_link(path, f"/nix/store/{HASH}-{expected}")
                pairs.extend([str(path), expected])

            user_link = root / "orion/Documents/user-owned"
            user_link.symlink_to(f"/nix/store/{HASH}-syncthing-orion-ignore")
            suffix_collision = root / "orion/Downloads/suffix-collision"
            self.make_legacy_link(
                suffix_collision,
                f"/nix/store/{HASH}-personal-stignore",
            )
            mismatched = root / "orion/Downloads/mismatched"
            self.make_legacy_link(
                mismatched,
                f"/nix/store/{HASH}-syncthing-apollo-ignore",
            )
            unrelated = root / "orion/Documents/unrelated"
            unrelated.symlink_to("/nix/store/xyz999-syncthing-discovery-ignore")
            nested = root / "orion/Documents/nested"
            nested.symlink_to(f"/tmp/{HASH}-syncthing-orion-ignore")
            regular = root / "orion/Documents/regular"
            regular.write_text("keep")
            directory_path = root / "orion/Documents/wanted"
            directory_path.mkdir()
            child = directory_path / "child"
            child.write_text("keep")

            survivors = [
                (user_link, "syncthing-orion-ignore"),
                (suffix_collision, "stignore"),
                (mismatched, "stignore"),
                (unrelated, "syncthing-orion-ignore"),
                (nested, "syncthing-orion-ignore"),
                (regular, "syncthing-orion-ignore"),
                (directory_path, "syncthing-orion-ignore"),
            ]
            for path, expected in survivors:
                pairs.extend([str(path), expected])

            for _ in range(2):
                subprocess.run(["bash", str(SCRIPT), *pairs], check=True)

            for relative, _ in managed:
                path = root / relative
                self.assertFalse(path.is_symlink())
                self.assertFalse(path.exists())
                self.assertEqual(list(path.parent.glob(".retire-syncthing-*")), [])
            self.assertTrue(user_link.is_symlink())
            self.assertTrue(suffix_collision.is_symlink())
            self.assertTrue(mismatched.is_symlink())
            self.assertTrue(unrelated.is_symlink())
            self.assertTrue(nested.is_symlink())
            self.assertEqual(regular.read_text(), "keep")
            self.assertEqual(child.read_text(), "keep")


class DeployVerifySyncthingContract(unittest.TestCase):
    def test_remaining_syncthing_hosts_require_active_service(self):
        recipe = (ROOT / "just/deploy.just").read_text()
        expected = (
            "case '{{target}}' in "
            "discovery|endeavour|kepler|pathfinder) "
            "systemctl is-active syncthing ;; "
            "*) echo 'not installed' ;; esac"
        )
        self.assertIn(expected, recipe)


if __name__ == "__main__":
    unittest.main()
