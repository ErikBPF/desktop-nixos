"""Evaluate development modules without building a host or running activation."""
import json
import subprocess
import unittest
from pathlib import Path


class ProjectIsolation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.policy = json.loads(subprocess.check_output([
            "nix", "eval", "--offline", "--impure", "--json", "--expr", '''
              let
                pkgs = (builtins.getFlake (toString ./.)).inputs.nixpkgs.legacyPackages.${builtins.currentSystem};
                dev = name: (import (./modules/dev + "/${name}.nix") {}).flake.modules.nixos."dev-${name}" { inherit pkgs; };
                direnv = (import ./modules/terminal/direnv.nix {}).flake.modules.home.direnv {
                  config.home.homeDirectory = "/home/test";
                };
              in {
                trust = direnv.programs.direnv.config.whitelist or {};
                npmSetup = ((dev "javascript").system.activationScripts or {}) ? npmSetup;
                variables = builtins.concatMap (name:
                  builtins.attrNames ((dev name).environment.sessionVariables or {})
                ) [ "javascript" "python" "java" "go" "dotnet" ];
                services = builtins.attrNames ((dev "python").systemd.user.services or {});
                packages = map (p: p.pname or p.name) (dev "python").environment.systemPackages;
              }
            '''
        ], cwd=Path(__file__).resolve().parents[2], text=True))

    def test_direnv_requires_approval(self):
        self.assertFalse(self.policy["trust"])

    def test_activation_leaves_npmrc_alone(self):
        self.assertFalse(self.policy["npmSetup"])

    def test_projects_choose_language_settings(self):
        self.assertLessEqual(set(self.policy["variables"]), {
            "JAVA_HOME", "JDK_HOME", "DOTNET_ROOT", "DOTNET_CLI_TELEMETRY_OPTOUT",
        })

    def test_specify_is_packaged(self):
        self.assertNotIn("uv-tool-specify-cli", self.policy["services"])
        self.assertIn("spec-kit", self.policy["packages"])
