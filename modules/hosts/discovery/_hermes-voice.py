"""Hermes command providers. Keep audio and recognizer diagnostics out of chat logs."""

import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FFMPEG = ["ffmpeg", "-nostdin", "-v", "error", "-y"]


def run(*args, **kwargs):
    return subprocess.run(args, cwd=ROOT, check=True, stderr=subprocess.DEVNULL,
                          timeout=45, **kwargs)


def check_ogg(audio):
    # FFmpeg can decode a truncated Opus prefix without reporting an error.
    header = audio.read(27)
    audio.seek(0)
    if not header.startswith(b"OggS"):
        return
    serial = header[14:18]
    index = 0
    while True:
        header = audio.read(27)
        if (len(header) != 27 or header[:5] != b"OggS\x00" or header[14:18] != serial
                or int.from_bytes(header[18:22], "little") != index):
            break
        segments = audio.read(header[26])
        size = sum(segments)
        if len(segments) != header[26] or len(audio.read(size)) != size:
            break
        if header[5] & 4:
            if audio.read(1):
                break
            audio.seek(0)
            return
        index += 1
    sys.exit("Incomplete Ogg voice note. Please resend.")


def listen(source, wav):
    with source.open("rb") as audio:
        check_ogg(audio)
        run(*FFMPEG, "-xerror", "-protocol_whitelist", "pipe", "-i", "pipe:0", "-t", "31",
            "-ar", "16000", "-ac", "1", wav, stdin=audio)
    with wave.open(str(wav)) as stream:
        if not 0 < stream.getnframes() <= 30 * 16000:
            sys.exit("Send a voice note of at most 30 seconds.")
    result = run("bin/sherpa-onnx-offline", "--whisper-language=pt",
                 "--whisper-encoder=asr/base-encoder.int8.onnx",
                 "--whisper-decoder=asr/base-decoder.int8.onnx",
                 "--tokens=asr/base-tokens.txt", wav, stdout=subprocess.PIPE)
    text = json.loads(result.stdout)["text"].strip()
    if not text:
        sys.exit("No speech recognized.")
    print(text)


def speak(source, wav, output):
    text = source.read_text(encoding="utf-8").strip()
    if not 0 < len(text) <= 2000:
        sys.exit("Speech requires 1 to 2000 characters.")
    run("bin/sherpa-onnx-offline-tts", "--vits-model=tts/pt_BR-faber-medium.onnx",
        "--vits-tokens=tts/tokens.txt", "--vits-data-dir=tts/espeak-ng-data",
        f"--output-filename={wav}", "--", text, stdout=subprocess.DEVNULL)
    codec = {".ogg": "libopus", ".mp3": "libmp3lame"}[output.suffix]
    run(*FFMPEG, "-i", wav, "-c:a", codec, output)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "speech.wav"
        try:
            if sys.argv[1] == "listen":
                listen(Path(sys.argv[2]), path)
            elif sys.argv[1] == "speak":
                speak(Path(sys.argv[2]), path, Path(sys.argv[3]).absolute())
            else:
                sys.exit("Unknown voice operation.")
        except (OSError, ValueError, KeyError, wave.Error, subprocess.SubprocessError):
            sys.exit("Local speech processing failed.")
