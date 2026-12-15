"""Exercise the same selector used by gh, devenv and direnv with disposable homes."""
import os
import runpy
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SELECTOR = ROOT / "modules/dev/_project-gh.sh"


class GithubContext(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(HOME=tmp.name, PATH=os.environ["PATH"], GH_CONFIG_DIR="original",
                        GH_TOKEN="ambient", GITHUB_TOKEN="ambient", GH_HOST="other")
        self.probe = 'printf "%s|%s|%s|%s" "$GH_CONFIG_DIR" "${GH_TOKEN-unset}" "${GITHUB_TOKEN-unset}" "$GH_HOST"'

    def run_in(self, cwd, *args):
        return subprocess.check_output(args, env=self.env, cwd=cwd, text=True)

    def select(self, cwd):
        return self.run_in(cwd, "bash", "-c", f'source "$1" && project_github && {self.probe}', "_", SELECTOR)

    def expected(self, field):
        return f"{self.home}/.config/gh-{field}|unset|unset|github.com"

    def test_siblings_fallback_and_kepler_physical_paths(self):
        for group, project, field in [("nstech", "dataplatform", "work"), ("erik", "homelab", "personal")]:
            physical = self.home / "fast" / group
            physical.mkdir(parents=True)
            (self.home / "Documents").mkdir(exist_ok=True)
            (self.home / "Documents" / group).symlink_to(physical)
            for root in ("Documents", "Projects"):
                for repo in (project, "a sibling/worktrees/task"):
                    path = self.home / root / group / repo
                    path.mkdir(parents=True)
                    self.assertEqual(self.select(path.resolve()), self.expected(field))
        other = self.home / "Documents/nstech-other"
        other.mkdir()
        self.assertEqual(self.select(other), "original|ambient|ambient|other")

    def test_direnv_exec_from_another_directory(self):
        direnv = shutil.which("direnv")
        if not direnv:
            package = subprocess.check_output([
                "nix", "build", "--no-link", "--print-out-paths",
                ".#nixosConfigurations.kepler.config.home-manager.users.erik.programs.direnv.package"
            ], cwd=ROOT, text=True).strip()
            direnv = package + "/bin/direnv"
        expression = """let
          host = (builtins.getFlake (toString ./.)).nixosConfigurations.kepler;
        in builtins.head (builtins.filter (p: (p.name or "") == "gh" && (p.meta.priority or 5) < 5)
          host.config.environment.systemPackages)"""
        gh = Path(subprocess.check_output([
            "nix", "build", "--no-link", "--print-out-paths", "--impure", "--expr", expression
        ], cwd=ROOT, text=True).strip()) / "bin/gh"
        for field, user in (("work", "erikbogado-nstech"), ("personal", "ErikBPF")):
            profile = self.home / ".config" / ("gh-" + field)
            profile.mkdir(parents=True)
            (profile / "hosts.yml").write_text(
                f"github.com:\n  user: {user}\n  oauth_token: fixture-{field}\n"
                f"  users:\n    {user}:\n      oauth_token: fixture-{field}\n")
        config = self.home / ".config/direnv"
        config.mkdir(parents=True)
        (config / "direnvrc").write_text(SELECTOR.read_text())
        for group, field in (("nstech", "work"), ("erik", "personal")):
            repo = self.home / "Documents" / group / "sibling"
            repo.mkdir(parents=True)
            (repo / ".envrc").write_text('export LOADED=1\n')
            self.run_in(self.home, direnv, "allow", repo)
            self.assertEqual(self.run_in(self.home, direnv, "exec", repo, "bash", "-c", self.probe),
                             self.expected(field))
            other = "nstech" if group == "erik" else "erik"
            caller = self.home / "Documents" / other
            caller.mkdir(exist_ok=True)
            with self.subTest(target=group):
                result = self.run_in(caller, direnv, "exec", repo, gh, "auth", "token", "--no-refresh")
                self.assertEqual(result.strip(), "fixture-" + field)

    def test_review_app_uses_its_own_explicit_identity(self):
        env = runpy.run_path(str(ROOT / "scripts/pr-review/tokens.py"))["gh_env"]("app-fixture")
        self.env.update({k: v for k, v in env.items() if k in ("GH_TOKEN", "GH_USE_EXPLICIT_TOKEN")})
        self.env.pop("GITHUB_TOKEN")
        repo = self.home / "Documents/erik/desktop-nixos"
        repo.mkdir(parents=True)
        self.assertEqual(self.select(repo), "original|app-fixture|unset|other")
