"""Run inside the pinned Hermes image with no network or user state."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/opt/hermes")
from tools.transcription_tools import transcribe_audio
from tools.tts_tool import text_to_speech_tool

from gateway.platforms.base import build_auto_tts_output_path
from agent.file_safety import is_write_denied

assert is_write_denied("/tmp/unrelated")
requested = build_auto_tts_output_path("discord")
result = json.loads(text_to_speech_tool("O compromisso é na quinta-feira às três da tarde.", requested))
assert result["success"], result
ogg = result["file_path"]
assert ogg.endswith(".ogg") and Path(ogg).read_bytes().startswith(b"OggS")
mp3 = "/tmp/incoming note.mp3"
subprocess.run(["ffmpeg", "-v", "error", "-i", ogg, "-c:a", "libmp3lame", mp3], check=True)
for path in (mp3, ogg):
    transcript = transcribe_audio(path, source="gateway")
    assert transcript["success"], transcript
    text = transcript["transcript"].lower()
    assert "compromisso" in text and "quinta" in text, text

damaged = Path("/tmp/damaged.mp3")
data = bytearray(Path(mp3).read_bytes())
assert len(data) > 15000
data[9000:14000] = bytes(5000)
damaged.write_bytes(data)
assert not transcribe_audio(str(damaged))["success"], "damaged note accepted"

bad = Path("/tmp/bad.wav")
bad.write_bytes(b"invalid audio" * 300)
assert not transcribe_audio(str(bad))["success"]
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
                "-t", "31", "/tmp/long.wav"], check=True)
failure = transcribe_audio("/tmp/long.wav")
assert not failure["success"] and "30 seconds" in str(failure), failure
print("PASS Portuguese MP3, Opus, malformed and overlong voice notes")

from types import SimpleNamespace
from gateway.config import Platform
from gateway.platforms.base import MessageType
from gateway.run_voice import GatewayVoiceMixin
from plugins.platforms.discord.adapter import DiscordAdapter
from plugins.platforms.telegram.adapter import TelegramAdapter

runner = GatewayVoiceMixin()
runner._voice_mode = {}
for cls, platform in ((DiscordAdapter, Platform.DISCORD), (TelegramAdapter, Platform.TELEGRAM)):
    adapter = object.__new__(cls)
    adapter.platform = platform
    adapter._auto_tts_default = False
    adapter._auto_tts_enabled_chats = set()
    adapter._auto_tts_disabled_chats = set()
    runner._sync_voice_mode_state_to_adapter(adapter)
    if platform == Platform.DISCORD:
        kind = adapter._attachment_message_type(SimpleNamespace(content_type="audio/ogg", is_voice_message=True))
    else:
        kind = adapter._media_message_type(SimpleNamespace(sticker=None, photo=None, video=None, audio=None, voice=True))
    assert kind == MessageType.VOICE
    event = SimpleNamespace(source=SimpleNamespace(chat_id="123"), message_type=kind)
    assert adapter._wants_auto_tts(event, "fixture", None, "Olá", [])
    event.message_type = MessageType.TEXT
    assert not adapter._wants_auto_tts(event, "fixture", None, "Olá", [])
    adapter._auto_tts_disabled_chats.add("123")
    event.message_type = kind
    assert not adapter._wants_auto_tts(event, "fixture", None, "Olá", [])
print("PASS Discord and Telegram voice, text and opt-out")
