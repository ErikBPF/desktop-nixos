import json
from pathlib import Path
import re
import subprocess

import pytest


ROOT = Path(__file__).parents[2]
CODEX_MODULE = ROOT / "modules/dev/codex.nix"
CLAUDE_MODULE = ROOT / "modules/dev/claude-code.nix"
SKILLS = (
    "codehero",
    "cr",
    "cr-request",
    "go",
    "grill",
    "ip",
    "map",
    "party",
    "pl",
    "pr-review",
    "rv",
)


def test_codex_workflow_skills_are_user_global():
    codex_module = CODEX_MODULE.read_text()
    claude_module = CLAUDE_MODULE.read_text()

    for name in SKILLS:
        skill = ROOT / "modules/dev/codex-skills" / name
        assert skill.joinpath("SKILL.md").is_file()
        assert skill.joinpath("agents/openai.yaml").is_file()
        assert (
            f'home.file.".agents/skills/{name}".source = ./codex-skills/{name};'
            in codex_module
        )
        assert (
            f'file.".claude/skills/{name}".source = ./codex-skills/{name};'
            in claude_module
        )

    assert (ROOT / "modules/dev/codex-skills/pl/references/bdd-feature.md").is_file()


def test_global_pl_skill_is_repository_agnostic():
    skill = ROOT / "modules/dev/codex-skills/pl/SKILL.md"

    assert "docs/proposal-index.md" not in skill.read_text()


def test_rendered_profiles_include_shared_policy_once():
    """Check Home Manager output, including the pinned profile modules."""
    profiles = json.loads(subprocess.check_output([
        "nix", "eval", "--json",
        ".#nixosConfigurations.kepler.config.home-manager.users.erik",
        "--apply", """
        h: {
          codex = h.home.file.".codex/AGENTS.md".source.text;
          opencode = h.xdg.configFile."opencode/AGENTS.md".text;
          claude = builtins.readFile h.home.file.".claude/AGENT_POLICY.md".source;
        }
        """,
    ], cwd=ROOT))
    policy = (ROOT / "modules/dev/agent-policy.md").read_text().strip()
    assert policy
    for client, instructions in profiles.items():
        assert instructions.count(policy) == 1, client


def test_vendored_graphify_reference_links_resolve():
    for platform in ("codex", "opencode"):
        root = ROOT / "modules/dev/graphify-skills" / platform
        targets = set(re.findall(r"references/[a-z-]+\.md", (root / "SKILL.md").read_text()))
        assert "references/extraction-spec.md" in targets
        for target in targets:
            assert (root / target).is_file(), f"{platform}: missing {target}"
            ignored = subprocess.run(
                ["git", "check-ignore", "-q", str(root / target)], cwd=ROOT
            )
            assert ignored.returncode == 1, f"{platform}: ignored skill dependency {target}"


@pytest.fixture
def claude_activation(tmp_path):
    script = subprocess.check_output(
        ["nix", "eval", "--raw", "--impure", "--expr", """
        let module = (import ./modules/dev/claude-code.nix { inputs = {}; })
          .flake.modules.home.claude-code;
        in (module {
          config = {};
          lib.hm.dag.entryAfter = _: script: script;
          lib.getExe = name: name;
          pkgs = { gnugrep = "grep"; gnused = "sed"; };
        }).home.activation.includeClaudeAgentPolicy
        """], cwd=ROOT, text=True,
    )
    instructions = tmp_path / ".claude/CLAUDE.md"
    instructions.parent.mkdir()

    def activate(dry=False):
        run = "run() { :; }" if dry else 'run() { "$@"; }'
        subprocess.run(
            ["bash", "-eu", "-c", 'HOME="$1"\n' + run + "\n" + script, "activation", str(tmp_path)],
            check=True,
        )

    return instructions, activate


@pytest.mark.parametrize("original", [None, "", "My rules\n", "My rules\n@AGENT_POLICY.md\r\n"])
def test_claude_policy_import(claude_activation, original):
    """profile-instructions.feature — Claude imports the shared policy on activation."""
    instructions, activate = claude_activation
    if original is not None:
        instructions.write_bytes(original.encode())
    activate(dry=True)
    assert (instructions.read_bytes().decode() if instructions.exists() else None) == original
    expected = original or ""
    if "@AGENT_POLICY.md" not in expected:
        expected = "@AGENT_POLICY.md\n" + expected
    for _ in range(2):
        activate()
        assert instructions.is_file() and instructions.read_bytes() == expected.encode()


def test_claude_preserves_links(claude_activation):
    """preserve-instruction-links.feature — User-managed symlinks stay under user control."""
    instructions, activate = claude_activation
    target = instructions.parent / "managed"
    target.write_text("External rules\n")
    instructions.symlink_to(target)
    activate()
    assert instructions.is_symlink() and target.read_text() == "External rules\n"
