_: {
  flake.modules.home.direnv = _: {
    programs.direnv = {
      enable = true;
      nix-direnv.enable = true;
      enableBashIntegration = true;
      config.global = {
        hide_env_diff = true;
        warn_timeout = "10s";
        disable_stdin = true;
      };
    };
  };
}
