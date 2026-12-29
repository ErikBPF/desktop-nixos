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


def test_primary_has_only_apollo_chat_and_text_auxiliaries():
    primary = (ROOT / "hermes-oci.nix").read_text()
    assert 'default = "qwen4-basalt"' in primary
    assert 'context_length = 262144' in primary
    assert 'deepseek-v4.1-flash' not in primary
    assert 'agent.disabled_toolsets = ["vision"]' in primary


def test_existing_wiki_job_uses_allowed_romozina_model():
    assert 'model="qwen4-basalt"' in (ROOT / "hermes-wiki.nix").read_text()
