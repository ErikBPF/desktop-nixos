# Workstation development isolation

The shared profile supplies language tools. Projects own framework versions and build flags. Python keeps pytest, coverage and PyYAML for fleet checks. Neovim already provides Black and isort. Codex supplies its own tomlkit and the Authentik model runs in `ak shell`. The locked nixpkgs provides `specify` through spec-kit 1.1.0. Login no longer installs it from Git.

## Before switching

1. Check that each project declares its notebook, web or database dependencies. Run its own tests in a clean project shell. For scripts outside a project, use an isolated environment with explicit dependencies. Review any dependency on inherited Node, JVM, Go or Python settings. Java and .NET installation roots remain available.
2. Review each project's `.envrc` and the code it loads before granting access. Run `direnv allow .` in that checkout only after review. Repeat after changes. Existing explicit grants persist.
3. OpenCode skips a backend when its checkout is missing. After creating the checkout, start the unit explicitly even if it has no .envrc. If the checkout uses direnv, approve it before starting the unit. For an enabled OpenCode backend, check the unit's working directory and `XDG_DATA_HOME` in the generated configuration. The backend uses a separate direnv approval database. From that exact checkout, after reviewing the file for unattended execution, run `XDG_DATA_HOME="$backend_data_home" direnv allow .` with `backend_data_home` set to the unit's absolute project data directory. Repeat separately for each enabled backend. Missing approval blocks startup. After approval, clear any start limit with `systemctl --user reset-failed UNIT` and restart the affected unit with `systemctl --user restart UNIT`. Never grant a blanket directory exemption.
4. In a fresh login, verify `type -a specify gh devenv`. An older uv install can shadow the system executable. Preserve user-managed installations and npm settings. Activation no longer rewrites `~/.npmrc`. Previously written prefixes and audit settings can persist. Review them locally without sharing the file.

## Evidence and recovery

`pytest -q tests/erik-profile/test_isolation.py` failed all four assertions before the change and passed all four afterward. These checks evaluate individual modules. A disposable direnv fixture blocked an unapproved file, accepted the reviewed version, required fresh approval under a separate data root and rejected changed content. No production environment files were used.

Run `pytest -q tests/erik-profile` for composed profile and identity checks. Verify both OpenCode services and package resolution in a disposable session before rollout. No closure savings or live startup results are claimed. If a project fails, restore its missing dependency in its own environment. For a host regression, return to the known-good generation, remembering that the old generation restores blanket trust and npm activation writes.
