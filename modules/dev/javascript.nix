_: {
  flake.modules.nixos.dev-javascript = {pkgs, ...}: {
    environment.systemPackages = with pkgs; [
      nodejs_24 # npm is bundled with nodejs
      yarn
      pnpm
      typescript
      typescript-language-server
      eslint
      prettier
      nodemon
      npm-check-updates
    ];
  };
}
