{
  config,
  pkgs,
}:
# Force OSC 8 only for interactive OpenCode. Redirected output stays plain.
pkgs.writeShellScriptBin "opencode" ''
  if [ -t 1 ]; then
    export FORCE_HYPERLINK=1
  fi
  exec ${config.programs.opencode.package}/bin/opencode "$@"
''
