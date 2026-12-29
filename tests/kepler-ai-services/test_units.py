import pathlib


ROOT = pathlib.Path(__file__).resolve().parents[2]
HOST = ROOT / "modules/hosts/orion"


def test_orion_registers_both_ai_services():
    host = (HOST / "default.nix").read_text()
    assert "m.nixos.orion-parakeet" in host
    assert "m.nixos.orion-whisper" in host


def test_parakeet_unit_shape():
    unit = (HOST / "orion-parakeet.nix").read_text()
    assert "flake.modules.nixos.orion-parakeet" in unit
    assert "--port 9001" in unit
    assert "PARAKEET_DEVICE = \"Vulkan0\"" in unit
    assert "RequiresMountsFor = \"/opt/models\"" in unit
    assert "StateDirectory = \"parakeet\"" in unit
    assert "Restart = \"always\"" in unit


def test_whisper_unit_shape():
    unit = (HOST / "orion-whisper.nix").read_text()
    assert "flake.modules.nixos.orion-whisper" in unit
    assert "vulkanSupport = true" in unit
    assert "--port 9000" in unit
    assert "-l pt" in unit
    assert "--inference-path /v1/audio/transcriptions" in unit
    assert "RequiresMountsFor = \"/opt/models\"" in unit
    assert "StateDirectory = \"whisper\"" in unit


def test_both_units_share_the_vram_budget_note():
    for name in ("orion-parakeet.nix", "orion-whisper.nix"):
        text = (HOST / name).read_text()
        assert "VRAM" in text, f"{name} must record the co-residency budget"


def test_orion_serves_the_ha_router_and_vulkan_stacks():
    assert "m.nixos.orion-pqnld" in (HOST / "default.nix").read_text()
    router = (HOST / "pqnld.nix").read_text()
    assert "hosts.orion.tailscaleIp" in router
    assert "http://127.0.0.1:8088" in router
    stacks = (HOST / "compose.nix").read_text()
    for name in ("qwen4b-gpu", "retrieval-vulkan"):
        assert f'"{name}"' in stacks
