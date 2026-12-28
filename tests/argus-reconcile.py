import runpy
from pathlib import Path
from datetime import datetime, timezone

script = Path(__file__).resolve().parents[1] / "scripts/argus-reconcile.py"
assert script.exists(), "missing Argus reconciliation"
mod = runpy.run_path(str(script))
now = datetime.now(timezone.utc)
rule = dict(uid="test", state="inactive", health="ok", isPaused=False, lastEvaluation=now.isoformat())
assert mod["inactive"]([rule], now) == {"test"}
for change in [dict(state="pending"), dict(state="firing"), dict(isPaused=True),
               dict(health="error"), dict(lastEvaluation="2000-01-01T00:00:00Z")]:
    assert not mod["inactive"]([{**rule, **change}], now)
message = dict(author=dict(id=mod["BOT"]), content="resolved · test · kepler · since 2026-12-28 02:00 UTC")
safe = mod["safe"]
assert safe([message], {"test"})
assert not safe([message], set())
assert not safe([message, dict(author=dict(id="other"), content="investigate")], {"test"})
assert not safe([{**message, "content": "new episode #2 · test · kepler"}], {"test"})
assert not safe([message] * 100, {"test"})
assert not safe([{**message, "content": "resolved · authentik-offsite-aging · kepler · since 2026-12-28 02:00 UTC"}],
                {"authentik-offsite-aging"})
assert not safe([message, {**message, "content": "repeat #2 · other · kepler"}], {"test"})
assert not safe([{**message, "pinned": True}], {"test"})
