"""Exercise both Just recipes with offline substitutes for SSH, curl and SOPS."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Overlap(unittest.TestCase):
    def test_existing_credential(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name, body in {
                "sops": "echo synthetic",
                "ssh": 'exec bash -c "${!#}"',
                "curl": """
                if [[ "$*" != *"--request LIST"* ]]; then
                    echo mutation >>"$TRACE"
                    exit 1
                fi
                while [[ $1 != --output ]]; do shift; done
                echo '{"data":{"keys":["synthetic"]}}' >"$2"
                echo LIST >>"$TRACE"
                echo 200""",
            }.items():
                tool = directory / name
                tool.write_text("#!/usr/bin/env bash\nset -eu\n" + body)
                tool.chmod(0o700)
            for scope in ("project-iam", "fleet-reader"):
                trace = directory / scope
                result = subprocess.run(
                    ["just", "--no-dotenv", f"capture-harbor-{scope}-approle-secrets"],
                    cwd=ROOT,
                    capture_output=True,
                    timeout=10,
                    env=dict(
                        os.environ,
                        PATH=tmp + ":" + os.environ["PATH"],
                        TRACE=str(trace),
                    ),
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(trace.read_text().splitlines(), ["LIST"])
