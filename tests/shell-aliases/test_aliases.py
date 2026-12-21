from pathlib import Path


ALIASES = Path(__file__).parents[2] / "modules/shell/_aliases.nix"
AGENT_POLICY = Path(__file__).parents[2] / "modules/dev/agent-policy.md"
CLAUDE = Path(__file__).parents[2] / "modules/dev/claude-code.nix"
CODEX = Path(__file__).parents[2] / "modules/dev/codex.nix"
FLAKE = Path(__file__).parents[2] / "flake.nix"
TMUX = Path(__file__).parents[2] / "modules/terminal/tmux.nix"
ZSH = Path(__file__).parents[2] / "modules/shell/zsh.nix"


def test_codex_and_homelab_shortcuts():
    aliases = ALIASES.read_text()

    assert 'c = "codex --dangerously-bypass-approvals-and-sandbox";' in aliases
    assert (
        'cc = "code . ; codex --dangerously-bypass-approvals-and-sandbox";'
        in aliases
    )
    assert 'lab = "cd ~/Documents/erik/homelab";' in aliases


def test_codex_and_claude_share_repository_policy():
    assert AGENT_POLICY.exists()

    policy = AGENT_POLICY.read_text()
    codex = CODEX.read_text()
    claude = CLAUDE.read_text()

    for rule in (
        "Before scanning siblings, read an explicit manifest",
        "group by absolute `git-common-dir`",
        "Create manual worktrees under repo-local `worktrees/`",
        "Use Graphify when requested or `graphify-out/graph.json` exists",
        "merged graphs are discovery-only unless cross-repo edges exist",
        "Graphs are caches",
        "Never bypass sensitive-file skips",
        "Use `rg`/source for unsupported formats",
    ):
        assert rule in policy

    assert "builtins.readFile ./agent-policy.md" in codex
    assert '".claude/AGENT_POLICY.md"' in claude
    assert "./agent-policy.md" in claude
    assert "includeClaudeAgentPolicy" in claude
    assert "@AGENT_POLICY.md" in claude


def test_umbrella_herdr_entrypoints_and_version():
    aliases = ALIASES.read_text()
    for name in ("hg", "hgs", "hlab", "hr", "hdap"):
        assert f"\n  {name} =" not in aliases
    assert 'herdr.url = "github:herdrdev/herdr/v0.8.0";' in FLAKE.read_text()


def test_homelab_tmux_profile_opens_eight_windows_without_killing_sessions():
    aliases = ALIASES.read_text()
    tmux = TMUX.read_text()

    assert 'tlab = "tmux-homelab";' in aliases
    assert 'name = "tmux-homelab";' in tmux
    assert 'for window in {2..8}; do' in tmux
    assert '-n shell-1 -c "$repo"' in tmux
    assert '-n "shell-$window" -c "$repo"' in tmux
    assert 'tmux list-windows -t "=$session"' in tmux
    assert "tmux-homelab: existing session has" in tmux


def test_high_value_shortcuts_without_unsafe_duplicates():
    aliases = ALIASES.read_text()

    for shortcut in (
        'j = "just";',
        'lg = "lazygit";',
        'ld = "lazydocker";',
        'hl = "herdr session list";',
        'hal = "herdr agent list";',
    ):
        assert shortcut in aliases

    toolbox = (ALIASES.parents[1] / "packages/shared.nix").read_text()
    assert 'k9 = "k9s";' in toolbox
    assert 'k9 = "k9s";' not in aliases

    for removed in ("nrs =", "gpu =", "code =", "cx =", "cxc =", "cata ="):
        assert f"\n  {removed}" not in aliases

    zsh = ZSH.read_text()
    assert "clipfiles() {" in zsh
    assert 'command cat -- "$@" | wl-copy' in zsh
