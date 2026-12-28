from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "modules/hosts/discovery"


def test_only_romozina_has_local_voice():
    primary = (ROOT / "hermes-oci.nix").read_text()
    others = (ROOT / "hermes-agents.nix").read_text()
    assert ":/opt/speech:ro" in primary
    assert "/opt/speech" not in others
    for operation in ("listen", "speak"):
        assert f"/opt/speech/voice.py {operation} {{input_path}}" in primary
    assert 'voice.auto_tts = true;' in primary
