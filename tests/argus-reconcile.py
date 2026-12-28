import runpy
from unittest.mock import Mock, patch
from pathlib import Path
from datetime import datetime, timezone

script = Path(__file__).resolve().parents[1] / "scripts/argus-reconcile.py"
assert script.exists(), "missing Argus reconciliation"
mod = runpy.run_path(str(script))
now = datetime.now(timezone.utc)
rule = dict(uid="test", state="inactive", health="ok", isPaused=False, lastEvaluation=now.isoformat())
clear = mod["inactive"]([rule], now)
assert clear == {"test": now.timestamp() + 300}
for change in [dict(state="pending"), dict(state="firing"), dict(isPaused=True),
               dict(health="error"), dict(lastEvaluation="2000-01-01T00:00:00Z")]:
    assert not mod["inactive"]([{**rule, **change}], now)
message = dict(author=dict(id=mod["BOT"]), content="resolved · test · kepler · since 2026-12-28 02:00 UTC")
safe = mod["safe"]
assert safe([message], clear)
assert not safe([message], {})
assert not safe([message, dict(author=dict(id="other"), content="investigate")], clear)
assert not safe([{**message, "content": "new episode #2 · test · kepler"}], clear)
assert not safe([message] * 100, clear)
assert not safe([{**message, "content": "resolved · authentik-offsite-aging · kepler · since 2026-12-28 02:00 UTC"}],
                {"authentik-offsite-aging": now.timestamp() + 300})
assert not safe([message, {**message, "content": "repeat #2 · other · kepler"}], clear)
assert not safe([{**message, "pinned": True}], clear)


thread = dict(id="123", parent_id=mod["INCIDENTS"], owner_id=mod["BOT"], flags=0,
              thread_metadata=dict(locked=False), last_message_id="456")
for expiry, expected in [(101, False), (103, True)]:
    requests = Mock()
    clock = [100]

    def request(method, url, **kwargs):
        if url.endswith("active"):
            body = {"threads": [thread]}
        elif "messages?" in url:
            body = [dict(message, id="456")]
        elif method == "GET":
            clock[0] = 102
            body = thread
        else:
            assert method == "PATCH" and kwargs["json"] == {"archived": True}
            body = {"thread_metadata": {"archived": True}}
        return Mock(json=lambda: body)

    requests.request.side_effect = request
    with patch.dict("sys.modules", requests=requests), patch.dict("os.environ", DISCORD_BOT_TOKEN="fixture"), patch("time.time", lambda: clock[0]):
        mod["reconcile"]({"test": expiry}, True)
    assert (requests.request.call_count == 4) == expected
