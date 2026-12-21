{
  config,
  inputs,
  lib,
  ...
}: {
  config.flake.modules.home.theme = {
    imports = [inputs.nix-colors.homeManagerModules.default];
    inherit (config) colorScheme;
  };

  options.colorScheme = lib.mkOption {
    type = lib.types.attrs;
    default = inputs.nix-colors.colorSchemes.tokyo-night-dark;
    description = "nix-colors color scheme, consumed by all desktop modules";
  };
}
