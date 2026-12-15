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
   the managed CLI configuration, checks its token against the pending file,
   and runs the probes above without relying on the current shell's identity.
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
