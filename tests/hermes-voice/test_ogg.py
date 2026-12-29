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
    corrupt = bytearray(note)
    corrupt[len(note) // 2] ^= 1
    source.write_bytes(corrupt)
    with pytest.raises(SystemExit, match="Corrupt Ogg"):
        listen(source, tmp_path / "decoded.wav")
    source.write_bytes(note)
    with source.open("rb") as audio:
        voice["check_ogg"](audio)
        assert audio.tell() == 0


@pytest.mark.parametrize("suffix", ["mp3", "wav"])
def test_probe_preserves_decoded_audio(tmp_path, suffix):
    source = tmp_path / f"note.{suffix}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2", source], check=True)
    def decode(audio):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "s16le", "-"], stdin=audio)
    with source.open("rb") as audio:
        expected = decode(audio)
    with voice["open_note"](source) as audio:
        assert decode(audio) == expected
