"""Run the snapshot preparation against a fake OpenBao CLI."""
from pathlib import Path
import os
import time
import subprocess
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[2] / "modules/hosts/discovery/vault.nix"


class SnapshotPreparation(unittest.TestCase):
    def test_only_publish_complete_snapshots(self):
        body = MODULE.read_text().split("services.restic.backups.vault = {", 1)[1]
        script = body.split("backupPrepareCommand = ''", 1)[1].split("'';", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "openbao.snap"
            script = (script.replace("${bao}", "bao").replace("${addr}", "unused")
                      .replace("${pkgs.coreutils}/bin/", "").replace("${snapFile}", str(target))
                      .replace("/run/secrets/vault_snapshot_token", str(root / "token")))
            self.assertNotIn("${", script)
            fake = """
            bao() {
                if [[ $1 == token && $2 == renew ]]; then
                    [[ $scenario != expired ]] || return 1
                    renewed=yes
                    return 0
                fi
                [[ $scenario == empty ]] && return 0
                echo fresh > "$5"
                [[ $scenario != denied && $renewed == yes ]]
            }
            """
            for scenario in ("denied", "no-token", "expired", "empty", "success"):
                with self.subTest(scenario=scenario):
                    (root / "token").write_text("" if scenario == "no-token" else "fixture")
                    target.write_text("original")
                    result = subprocess.run(["bash", "-c", f"scenario={scenario}\n" + fake + script],
                                            cwd=root, capture_output=True, timeout=5)
                    self.assertEqual(result.returncode == 0, scenario == "success")
                    self.assertEqual(target.read_text(), "fresh\n" if scenario == "success" else "original")
                    self.assertEqual(sorted(p.name for p in root.iterdir()), ["openbao.snap", "token"])

    def test_offsite_copies_reject_stale_files(self):
        source = MODULE.read_text()
        script = source.split("requireFreshSnapshot = ''", 1)[1].split("'';", 1)[0]
        self.assertEqual(source.count("backupPrepareCommand = requireFreshSnapshot;"), 3)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "openbao.snap"
            path.write_text("fixture")
            script = script.replace("${snapFile}", str(path))
            now = int(time.time())
            midnight = int(time.mktime((*time.localtime(now)[:3], 0, 0, 0, 0, 0, -1)))
            for stamp in (midnight - 1, now + 3600, now):
                os.utime(path, (stamp, stamp))
                result = subprocess.run(["bash", "-c", "sleep() { :; }\n" + script], timeout=5)
                self.assertEqual(result.returncode == 0, stamp == now)

            # A persistent remote timer can run before the local capture at boot.
            path.unlink()
            catchup = 'sleep() { echo fresh > "' + str(path) + '"; }\n'
            subprocess.run(["bash", "-c", catchup + script], check=True, timeout=5)
