# HM-managed skills (`opencode-skills/`) plus slash-command wrappers for
# the workflow skills and their dependency closure; each command loads the
# shared skill from ~/.agents/skills or ~/.config/opencode/skills.
(builtins.listToAttrs (map (n: {
    name = "opencode/skills/${n}/SKILL.md";
    value.source = ./opencode-skills/${n}/SKILL.md;
  }) [
    "tdd-slice"
    "tdd"
    "party-elicitation"
  ]))
// (builtins.listToAttrs (map (n: {
    name = "opencode/command/${n}.md";
    value.source = ./opencode-commands/${n}.md;
  }) [
    "pl"
    "ip"
    "rv"
    "party"
    "map"
    "grill"
    "codehero"
    "cr"
    "go"
    "tdd"
  ]))
// {
  # The V2 client rewrites cli.json when its own settings change, which
  # replaces the HM symlink with a regular file. `force` keeps activation
  # idempotent instead of failing on the clobbered target.
  "opencode/cli.json" = {
    force = true;
    text = builtins.toJSON {
      "$schema" = "https://opencode.ai/v2/cli.json";
      theme = {
        name = "tokyonight";
        mode = "system";
      };
      # Let tmux/Ghostty own mouse selection. OpenCode's mouse capture
      # swallowed drag-selection in every pane, including its own
      # panels; the TUI remains keyboard-first.
      mouse = false;
      scroll = {
        speed = 3;
        acceleration = false;
      };
      # Vim-style half-page scrolling on Ctrl+J/K. Ctrl+J reaches the TUI
      # as the `linefeed` key on legacy terminals and through tmux, so
      # bind both names. Ctrl+K is a composer binding by default; free it
      # first, along with Ctrl+J's newline alias.
      keybinds = {
        "input.newline" = "shift+return,ctrl+return,alt+return";
        "input.delete.to.line.end" = "none";
        "session.half.page.down" = "linefeed,ctrl+j";
        "session.half.page.up" = "ctrl+k";
      };
      leader.timeout = 2000;
      diffs.view = "auto";
      attention = {
        notifications = true;
        sound = true;
        volume = 0.4;
        sound_pack = "opencode.default";
      };
      # Pi-equivalent coding authority also applies to interactive sessions.
      session.permissions = "autoaccept";
      session.sidebar = "auto";
      # tmux owns windowing; per-cwd tab pools leak sessions across
      # panes that share a checkout.
      tabs = {
        mode = "off";
        scope = "cwd";
        layout = "horizontal";
        indicators = "status";
      };
    };
  };
  # Vendored `graphify install --platform opencode` output (graphifyy
  # uv-tool binary v0.9.53); re-vendor under modules/dev/graphify-skills
  # when the uv tool is bumped. v2 reads this same ~/.config/opencode
  # tree, so no separate v2 skill path is needed.
  "opencode/skills/graphify".source = ./graphify-skills/opencode;
}
