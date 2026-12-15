# GitHub CLI credentials on managed hosts

The `erik-vault-agent.service` user unit renders `~/.config/gh/hosts.yml`
from OpenBao KV v2 at `secret/users/erik/github`. See
[the template](../../modules/services/erik-vault-agent.nix). A new render
can discard changes made by `gh auth login`, `gh auth refresh` or
`gh auth switch`. Store persistent changes in OpenBao.

| Field | GitHub.com login | Verification |
| --- | --- | --- |
| `work` (default for rotation) | `erikbogado-nstech` | Check login and access to `nstechhub/dataplatform-arrow` |
| `personal` | `ErikBPF` | Check login |

The rendered default is `ErikBPF`. The template's `user` and top-level
`oauth_token` must refer to the same account. A default-account probe can
return 404 for work repositories even after a successful work rotation.

## Project accounts

The workstation profile selects a single-account GitHub CLI directory for
each checkout family. This covers siblings, nested worktrees, local fallback
clones and Kepler's physical paths behind the Documents symlinks.

| Directory tree | GitHub login | CLI configuration |
| --- | --- | --- |
| `~/Documents/nstech`, `~/Projects/nstech` | `erikbogado-nstech` | `~/.config/gh-work` |
| `~/Documents/erik`, `~/Projects/erik` | `ErikBPF` | `~/.config/gh-personal` |

The workstation `gh` and `devenv` commands select by directory. The direnv
hook selects before loading a repository environment, including one with
its own `gh`. The `ow` backend uses work and `ol` uses personal. Selection
clears inherited `GH_TOKEN` and `GITHUB_TOKEN` and exports the config path.
Keep these variables out of project dotenv files and shell hooks. Review jobs
pass their own explicit installation or bot token. Git commit metadata, SSH
keys, remotes and organization SSO authorization are independent.

On Endeavour and Kepler, the same agent renders both single-account files
alongside the default multi-account file. On Challenger there is no personal
OpenBao reader. Sign in once per account in its own directory from a neutral
shell, choosing the expected account in the browser. Do this only on Challenger.

```bash
cd "$HOME"
env -u GH_TOKEN -u GITHUB_TOKEN GH_CONFIG_DIR="$HOME/.config/gh-work" gh auth login --hostname github.com --git-protocol ssh --skip-ssh-key
env -u GH_TOKEN -u GITHUB_TOKEN GH_CONFIG_DIR="$HOME/.config/gh-personal" gh auth login --hostname github.com --git-protocol ssh --skip-ssh-key
```

After activation, open a fresh shell and check both logins. Repeat inside any
project shell that provides its own CLI. Stop if the account is missing or wrong.

```bash
(cd ~/Documents/nstech/dataplatform && gh api user --jq .login)
(cd ~/Documents/erik/homelab && gh api user --jq .login)
```

Rollback restores the previous workstation generation. Start a fresh shell
and verify the default identity before using GitHub. Switching generations
does not revoke credentials or remove previously rendered files.

## Rotate one account

1. Obtain an OAuth-scoped GitHub.com credential for the intended account with
   the `workflow` scope needed to push workflow files. Fine-grained tokens
   are unsupported because this check requires `workflow` in `X-OAuth-Scopes`.
   Use the private handoff procedure to save just the credential as
   `erik-github-token.secrets.json` at the repository root, owned by you
   with mode 0600. The helper accepts a bare token or a JSON object with
   one `token` field. Keep shell tracing disabled.
2. Run `just rotate-erik-github-token work` or
   `just rotate-erik-github-token personal`. This validates the login
   and scope against GitHub without writing OpenBao. Work rotations also require
   repository access before the patch is offered. Failure removes the
   temporary copy. Success creates a separate mode-0600 file per rotation
   under the user runtime directory. The printed patch, verification and
   cleanup commands contain the exact path for that run.
3. From the repository root, run the printed `bao kv patch` with the
   [operator credentials](break-glass.md). The patch updates only the selected
   field. After it succeeds, restart the agent using the printed command.
4. Run the printed `--verify` command. It selects the specified account from
   the shared configuration and checks the active credential in the corresponding
   project configuration. Both must match the pending file before GitHub probes run.
   If the agent is still rendering, retry verification. After success, run
   the printed cleanup command and remove the original handoff if it still
   belongs to this rotation. If cancelling a rotation, remove its files too.

## Roll back one field

Select a known good KV v2 version. For example, set `version` to its number
and `account` to `work` or `personal` in a private Bash shell. Restore only
that field to preserve concurrent changes to the other account.

```bash
(
  set +x
  set -eu
  umask 077
  case "$account" in work|personal) ;; *) exit 2 ;; esac
  previous=$(mktemp "${XDG_RUNTIME_DIR:?}/github-rollback.XXXXXXXX")
  trap 'rm -f -- "$previous"' EXIT
  bao kv get -version="${version:?}" -field="$account" secret/users/erik/github >"$previous"
  test -s "$previous"
  bao kv patch secret/users/erik/github "$account=@$previous"
  systemctl --user restart erik-vault-agent
  bash scripts/rotate-erik-github-token.sh --verify "$account" "$previous"
)
```

If rendering has not finished, check the agent before repeating any write.
