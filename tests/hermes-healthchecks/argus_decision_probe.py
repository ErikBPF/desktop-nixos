"""Pinned Discord view and isolated runner. Never use a real client or host."""
import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

from gateway.config import Platform
from gateway import run
from gateway.session_context import set_session_vars, clear_session_vars
from hermes_cli import plugins

THREAD = 123456789012345678
MESSAGE = 123456789012345679
ALERT = """[Grafana] 🔴 warning · **discovery**
discovery/prowlarr: container reports unhealthy for >5 min · since 2026-10-26 09:09 UTC
[Rule](https://grafana.homelab.pastelariadev.com/alerting/grafana/container-unhealthy/view)"""


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


fix = load("ops_fix", "/opt/data/plugins/ops-fix/__init__.py")
Path("/opt/data/config.yaml").write_text("plugins:\n  enabled: [alert-dedupe, ops-fix]\n")
plugins.discover_plugins()
hook = next(cb for cb in plugins.iter_hook_callbacks("pre_llm_call") if hasattr(cb, "pending_prowlarr"))
ledger = sys.modules[hook.__module__]
runner = load("runner", "/fixture/ops-fix-runner.py")
runner.APPROVER = str(fix.OWNER)
runner.STATE_DIR = Path("/tmp/actions")
runner.container_status = Mock(return_value="running unhealthy")
runner.restart_container = Mock(return_value="running healthy")
fix.request = lambda data, timeout=8: runner.handle(data, {"containers": {"prowlarr": "discovery"}})
os.environ["ALERT_DEDUPE_LEDGER"] = "/tmp/ledger/episodes.json"
ledger._session_thread = lambda session: str(THREAD)
def interaction(user=fix.OWNER, thread=THREAD, message=MESSAGE, bot=False):
    return NS(user=NS(id=user, bot=bot), channel_id=thread, guild_id=fix.GUILD,
              message=NS(id=message), response=AsyncMock(), edit_original_response=AsyncMock())


async def main():
    chan = NS(guild=NS(id=fix.GUILD), parent_id=fix.INCIDENTS, archived=False,
              send=AsyncMock(return_value=NS(id=MESSAGE)))
    client = NS(loop=asyncio.get_running_loop(), get_channel=lambda tid: chan if tid == THREAD else None)
    gateway = NS(adapters={Platform.DISCORD: NS(_client=client)})
    tool = {"action": "restart_container", "target": "prowlarr"}
    real_notify = fix.notify
    with patch("http.client.HTTPSConnection") as conn, patch.object(Path, "read_text", return_value="X"*43):
        conn.return_value.getresponse.return_value.status = 200
        real_notify(THREAD, MESSAGE)
        args, _ = conn.return_value.request.call_args
        assert args[0:2] == ("POST", "/argus-incidents")
        assert args[3]["Click"] == f"https://discord.com/channels/{fix.GUILD}/{THREAD}/{MESSAGE}"
        assert b"X"*43 not in args[2] and "Actions" not in args[3]
        conn.return_value.getresponse.return_value.status = 301
        try:
            real_notify(THREAD, MESSAGE)
            raise AssertionError("redirect accepted")
        except OSError:
            pass
        assert conn.return_value.request.call_count == 2
    fix.notify = Mock(side_effect=OSError("synthetic outage"))
    session = set_session_vars(platform="discord", session_id="phone", thread_id=str(THREAD))
    with patch.object(run, "_gateway_runner_ref", return_value=gateway):
        for number, choice in enumerate(("refuse", "diagnose", "approve"), start=2):
            alert = ALERT.replace("09:09", f"09:{number:02d}")
            first = f"first-{number}"
            ledger.pre_llm_call(session_id="phone", turn_id=first, user_message=alert)
            assert not json.loads(await asyncio.to_thread(fix.handler, tool))["ok"]
            ledger.transform_llm_output(session_id="phone", turn_id=first, response_text="incident")
            unrelated = alert.replace("discovery/prowlarr:", "discovery/other:") + " ask prowlarr"
            ledger.pre_llm_call(session_id="phone", turn_id="wrong", user_message=unrelated)
            assert ledger.pending_prowlarr("phone", str(THREAD)) is None, "wrong container"
            ledger.pre_llm_call(session_id="phone", turn_id=str(number), user_message=alert)
            assert ledger.pending_prowlarr("other", str(THREAD)) is None
            with patch.object(fix, "request", return_value={"ok": False, "error": "already pending"}):
                assert not json.loads(await asyncio.to_thread(fix.handler, tool))["ok"]
            result = json.loads(await asyncio.to_thread(fix.handler, tool))
            assert result == {"ok": True, "pending": True, "ntfy_sent": False}, result
            view = chan.send.call_args.kwargs["view"]
            assert len(view.children) == 3
            for untrusted in (interaction(user=1), interaction(bot=True), interaction(thread=1), interaction(message=1)):
                await view.approve.callback(untrusted)
                untrusted.response.send_message.assert_awaited_once()
                assert not view.consumed
            rejected = interaction()
            rejected.response.edit_message.side_effect = OSError("synthetic Discord rejection")
            with patch.object(fix, "request") as submit:
                await getattr(view, choice).callback(rejected)
                assert not view.consumed and not view.is_finished()
                submit.assert_not_called()
            admitted = interaction()
            entered, release = asyncio.Event(), asyncio.Event()

            async def slow_ack(**kwargs):
                entered.set()
                await release.wait()

            admitted.response.edit_message.side_effect = slow_ack
            task = asyncio.create_task(getattr(view, choice).callback(admitted))
            await asyncio.wait_for(entered.wait(), timeout=2)
            duplicate = interaction()
            await view.approve.callback(duplicate)
            duplicate.response.send_message.assert_awaited_once()
            release.set()
            await task
            assert view.is_finished()
            await view.approve.callback(interaction())
            assert not json.loads(await asyncio.to_thread(fix.handler, tool))["ok"]
            assert view.consumed and runner.restart_container.call_count == int(choice == "approve")
            assert runner.container_status.call_count == number - 2
            ledger.transform_llm_output(session_id="phone", turn_id=str(number), response_text="pending")
        fix.notify.assert_called_with(THREAD, MESSAGE)
        ledger.pre_llm_call(session_id="phone", turn_id="fresh", user_message=ALERT)
        ledger.transform_llm_output(session_id="phone", turn_id="fresh", response_text="incident")
        ledger.pre_llm_call(session_id="phone", turn_id="repeat", user_message=ALERT)
        active = ledger.pending_prowlarr("phone", str(THREAD))
        assert active and active()
        ledger.pre_llm_call(session_id="phone", turn_id="late", user_message=ALERT.replace("09:09", "09:02"))
        assert active(), "delayed alert displaced the current decision"
        recovered = ALERT.replace("🔴", "🟢").replace("discovery/", "Previous condition: discovery/")
        ledger.pre_llm_call(session_id="phone", turn_id="recovery", user_message=recovered)
        assert not active(), "observed recovery must invalidate the outstanding view"
        assert ledger.pending_prowlarr("phone", str(THREAD)) is None
    clear_session_vars(session)
    for expired in (True, False):
        view = fix.decision_view(THREAD, "invalid", lambda: False)
        view.message = NS(id=MESSAGE)
        if expired:
            view.deadline = 0
        with patch.object(fix, "request") as request:
            await view.approve.callback(interaction())
            request.assert_not_called()
    print("PASS owner-only Discord callbacks, replay, expiry, recovery, notify failure, host actions")


asyncio.run(main())
