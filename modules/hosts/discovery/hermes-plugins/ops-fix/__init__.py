"""Narrow host-action tool for Argus: status and allowlisted container restart.

The Discord adapter authorizes clicks. The private socket runner owns the
allowlist, rate limit, execution and audit. The model cannot name a command,
a shell, or a host, and cannot widen its own capability from an alert payload.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import logging
import os
import socket
from typing import Any

logger = logging.getLogger(__name__)

GUILD = 1487679732215578774
INCIDENTS = 1521191614846865568
OWNER = 319270715129856010
SOCKET_ENV = "OPS_FIX_SOCKET"
MODE_ENV = "OPS_FIX_MODE"
DEFAULT_SOCKET = "/run/ops-fix/ops.sock"
ACTIONS = ("status", "restart_container")

SCHEMA = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": list(ACTIONS),
            "description": "status is read-only; restart_container asks Erik for a single restart.",
        },
        "target": {
            "type": "string",
            "description": "Container name exactly as allowlisted by the host runner.",
        },
    },
    "required": ["action", "target"],
    "additionalProperties": False,
}

DESCRIPTION = (
    "Read status or request approval to restart one allowlisted homelab container through the host runner. "
    "Use status freely. Use restart_container only when the alert is a repeat and "
    "the payload names the same target; the runner rejects anything not allowlisted "
    "and rate-limits repeats. Never invent a target."
)


def _socket_path() -> str:
    return os.environ.get(SOCKET_ENV) or DEFAULT_SOCKET


def _mode() -> str:
    return (os.environ.get(MODE_ENV) or "approval").strip().lower()


def request(payload: dict[str, Any], timeout: float = 90.0) -> dict[str, Any]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(_socket_path())
        client.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        raw = b""
        while b"\n" not in raw:
            chunk = client.recv(4096)
            if not chunk:
                break
            raw += chunk
    line = raw.split(b"\n", 1)[0]
    if not line:
        raise RuntimeError("runner closed the connection without a response")
    response = json.loads(line)
    if not isinstance(response, dict):
        raise ValueError("runner returned a non-object response")
    return response


def notify(thread, message):
    """Send a link only. ntfy has no authority to resolve a decision."""
    import base64
    import http.client
    from pathlib import Path

    if not all(re.fullmatch(r"[1-9][0-9]{16,19}", str(value)) for value in (thread, message)):
        raise ValueError("invalid Discord destination")
    password = Path("/run/credentials/argus-ntfy/password").read_text()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", password):
        raise ValueError("invalid publisher configuration")
    auth = base64.b64encode(f"svc-argus-ntfy-incident-publisher:{password}".encode()).decode()
    conn = http.client.HTTPSConnection("ntfy.homelab.pastelariadev.com", timeout=5)
    try:
        conn.request("POST", "/argus-incidents", b"Review a proposed Prowlarr restart on Discovery.", {
            "Authorization": "Basic " + auth,
            "Click": f"https://discord.com/channels/{GUILD}/{thread}/{message}",
            "Content-Type": "text/plain",
        })
        if not 200 <= conn.getresponse().status < 300:
            raise OSError("publisher rejected")
    finally:
        conn.close()


def decision_view(thread, ticket, active):
    import discord

    class Decision(discord.ui.View):
        message = None
        consumed = False
        acknowledging = False

        def __init__(self):
            super().__init__(timeout=300)
            self.deadline = time.monotonic() + 300

        async def on_timeout(self):
            if self.message and not self.consumed:
                await self.message.edit(content="Prowlarr restart expired. No action taken.", view=None)

        async def decide(self, interaction, action):
            if (interaction.user.bot or interaction.user.id != OWNER or interaction.guild_id != GUILD
                    or interaction.channel_id != thread or not self.message
                    or interaction.message.id != self.message.id or self.consumed or self.acknowledging
                    or time.monotonic() >= self.deadline):
                await interaction.response.send_message("Unavailable or unauthorized.", ephemeral=True)
                return
            self.acknowledging = True
            try:
                await interaction.response.edit_message(content=f"Prowlarr · {action} requested.", view=None)
            except Exception:
                logger.warning("Discord acknowledgement failed. No runner decision submitted.")
                return
            finally:
                self.acknowledging = False
            self.consumed = True
            self.stop()
            try:
                if action == "approve" and not active():
                    result = "Incident no longer confirmed active. No restart."
                else:
                    reply = await asyncio.to_thread(request, {
                        "action": action, "target": "prowlarr", "thread": str(thread),
                        "ticket": ticket, "actor": str(interaction.user.id),
                    }, 230)
                    if not reply.get("ok"):
                        result = "Runner refused or could not verify the action. Check service status."
                    elif action == "refuse":
                        result = "Refused. No restart."
                    else:
                        detail = str(reply.get("detail", "unknown"))
                        if not re.fullmatch(r"[a-z -]{1,60}", detail):
                            detail = "unknown"
                        label = "Restart result" if action == "approve" else "Read-only status"
                        result = f"{label} · {detail}"
            except Exception:
                result = "Decision could not be verified. Check status before retrying."
            await interaction.edit_original_response(content=f"Prowlarr on Discovery · {result}", view=None)

        @discord.ui.button(label="Approve once", style=discord.ButtonStyle.success)
        async def approve(self, interaction, button):
            await self.decide(interaction, "approve")

        @discord.ui.button(label="Refuse", style=discord.ButtonStyle.danger)
        async def refuse(self, interaction, button):
            await self.decide(interaction, "refuse")

        @discord.ui.button(label="Diagnose", style=discord.ButtonStyle.secondary)
        async def diagnose(self, interaction, button):
            await self.decide(interaction, "diagnose")

    return Decision()


async def post_decision(client, thread, active):
    channel = client.get_channel(thread) or await client.fetch_channel(thread)
    if (channel.guild.id != GUILD or channel.parent_id != INCIDENTS or channel.archived
            or not active(available=True)):
        raise ValueError("not an active incident thread")
    pending = await asyncio.to_thread(request, {
        "action": "propose", "target": "prowlarr", "thread": str(thread),
    }, 8)
    if not pending.get("ok"):
        return {"ok": False, "error": "Proposal unavailable or already pending."}
    if not active(available=True):
        return {"ok": False, "error": "Incident no longer active."}
    view = decision_view(thread, pending["ticket"], active)
    view.message = await channel.send(
        "Restart **prowlarr** on **Discovery** once? Only Erik can decide. "
        "Expires in five minutes. Diagnose checks status without restarting.",
        view=view,
    )
    # The runner holds the temporary reservation. Only a delivered message
    # should suppress subsequent repeats of this episode.
    if not active(delivered=True):
        view.stop()
        await view.message.edit(content="Decision withdrawn. No action taken.", view=None)
        return {"ok": False, "error": "Decision withdrawn."}
    try:
        await asyncio.to_thread(notify, thread, view.message.id)
        sent = True
    except Exception:
        logger.warning("Argus ntfy delivery failed; Discord decision remains available")
        sent = False
    return {"ok": True, "pending": True, "ntfy_sent": sent}


def propose():
    from gateway.config import Platform
    from gateway.run import _gateway_runner_ref
    from gateway.session_context import get_session_env
    from hermes_cli.plugins import iter_hook_callbacks

    if get_session_env("HERMES_SESSION_PLATFORM") != "discord":
        raise ValueError("Discord required")
    thread = int(get_session_env("HERMES_SESSION_THREAD_ID"))
    session = get_session_env("HERMES_SESSION_ID")
    ledger = next(cb for cb in iter_hook_callbacks("pre_llm_call") if hasattr(cb, "pending_prowlarr"))
    active = ledger.pending_prowlarr(session, str(thread))
    if not active:
        raise ValueError("repeat required")
    client = _gateway_runner_ref().adapters[Platform.DISCORD]._client
    future = asyncio.run_coroutine_threadsafe(post_decision(client, thread, active), client.loop)
    try:
        return future.result(timeout=30)
    except TimeoutError:
        future.cancel()
        raise


def handler(args: dict[str, Any], **_kw: Any) -> str:
    if _mode() == "off":
        return json.dumps({"ok": False, "error": "ops-fix is disabled"})
    action = str((args or {}).get("action") or "")
    target = str((args or {}).get("target") or "")
    if action not in ACTIONS:
        return json.dumps({"ok": False, "error": f"unsupported action {action!r}"})
    if not target or len(target) > 64:
        return json.dumps({"ok": False, "error": "a single allowlisted target is required"})
    try:
        if action == "restart_container":
            if _mode() != "approval" or target != "prowlarr":
                return json.dumps({"ok": False, "error": "No approval path for target."})
            return json.dumps(propose())
        return json.dumps(request({"action": action, "target": target}))
    except Exception:
        logger.warning("[ops-fix] runner or approval path unavailable")
        return json.dumps({"ok": False, "error": "runner unavailable or no eligible Discord incident"})


def register(ctx: Any) -> None:
    ctx.register_tool(
        name="ops_fix",
        toolset="ops_fix",
        schema=SCHEMA,
        handler=handler,
        description=DESCRIPTION,
        emoji="\U0001F6E0",
    )
