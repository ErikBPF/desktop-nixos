_: {
  flake.modules.nixos.dev-python = {pkgs, ...}: {
    environment.systemPackages = with pkgs; [
      # Fleet tests import pytest and YAML. Projects provide their own application dependencies.
      (python3.withPackages (p: [p.pytest p.pytest-cov p.pyyaml]))
      uv
      pyright
      ruff
      pre-commit
      spec-kit
    ];
  };
}
