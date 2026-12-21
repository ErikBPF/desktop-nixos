_: {
  flake.modules.nixos.dev-go = {pkgs, ...}: {
    environment.systemPackages = with pkgs; [
      go
      gopls
      go-tools
      delve
      gomodifytags
      gore
      gotests
      gotestsum
      golangci-lint
      gofumpt
      gosec
      govulncheck
      air
      richgo
      protoc-gen-go
      protoc-gen-go-grpc
    ];
  };
}
