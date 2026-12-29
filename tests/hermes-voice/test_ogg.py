import runpy
import subprocess
from pathlib import Path

import pytest

voice = runpy.run_path(str(Path(__file__).resolve().parents[2] / "modules/hosts/discovery/_hermes-voice.py"))


def test_truncated_opus_never_reaches_whisper(tmp_path, monkeypatch):
    source = tmp_path / "note.ogg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=12",
                    "-c:a", "libopus", source], check=True)
    note = source.read_bytes()
    listen = voice["listen"]
    def decode(*args, **kwargs):
        assert args[0] == "ffmpeg", "incomplete audio reached Whisper"
        return voice["run"](*args, **kwargs)
    monkeypatch.setitem(listen.__globals__, "run", decode)
    for end in (len(note) // 2, note.rfind(b"OggS"), len(note) - 1):
        source.write_bytes(note[:end])
        with pytest.raises(SystemExit, match="Incomplete Ogg"):
            listen(source, tmp_path / "decoded.wav")
    source.write_bytes(note)
    with source.open("rb") as audio:
        voice["check_ogg"](audio)
        assert audio.tell() == 0
