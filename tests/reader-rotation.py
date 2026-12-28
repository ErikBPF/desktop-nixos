"""Run the actual preparation boundary with synthetic issuer and store adapters."""

import datetime as dt
import json
import runpy
import tempfile
from pathlib import Path

script = (
    Path(__file__).resolve().parents[1]
    / "scripts/capture-harbor-fleet-publisher-secret-id.py"
)
owner = runpy.run_path(str(script))
now = dt.datetime.now(dt.timezone.utc)


def exercise(mode):
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        store = directory / "store"
        store.write_bytes(b"original")
        issued = []

        def call(path, data=None):
            if path == "/secret-id/lookup":
                days = 30 if data["secret_id"] == "new" else 2
                if mode == "early":
                    days = 11
                if mode == "expired":
                    days = -1
                return {
                    "data": {
                        "secret_id_ttl": 7776000 if mode == "wrong-ttl" else 2592000,
                        "secret_id_num_uses": 0,
                        "expiration_time": (now + dt.timedelta(days=days)).isoformat(),
                    }
                }
            assert path == "/secret-id" and data == {}
            issued.append(1)
            if mode == "timeout":
                raise TimeoutError
            if mode == "race":
                assert not attempt()
            return {"data": {"secret_id": "new"}}

        def save(value):
            assert value == "new"
            if mode == "save":
                raise OSError
            store.write_bytes(b"encrypted")

        def attempt():
            if "prepare" not in owner:
                return False
            try:
                owner["prepare"]("kepler-reader", "old", call, save, directory)
                return True
            except (ValueError, OSError):
                return False

        assert attempt() == (mode in ("ok", "race")), mode
        assert not attempt()
        assert len(issued) == (0 if mode in ("early", "expired", "wrong-ttl") else 1)
        assert store.read_bytes() == (
            b"encrypted" if mode in ("ok", "race") else b"original"
        )
        assert "new" not in json.dumps([p.read_text() for p in directory.iterdir()])


for case in ("ok", "race", "timeout", "save", "early", "expired", "wrong-ttl"):
    exercise(case)
print("PASS: Single generation survives retries / Uncertain issuance blocks replay")
