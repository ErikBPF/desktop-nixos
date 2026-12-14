# The GitHub CLI config on this host is generated

`~/.config/gh/hosts.yml` is **not** gh's own state on these hosts. It is rendered
by the `erik-vault-agent.service` user unit
(`modules/services/erik-vault-agent.nix`) from OpenBao
`secret/users/erik/github`, and the agent overwrites it on every start and
renewal. The service is imported by `kepler` and `endeavour`.

Consequences, all of which look like bugs if you do not know this:

- `gh auth refresh -s <scope>` **does not stick.** It writes the file; the next
  render replaces it. A scope the tooling needs - `workflow`, to push a file
  under `.github/workflows/`, is the one that bit us - must be on the token
  stored in OpenBao.
- `gh auth login` on the host is likewise discarded, and is only useful as a step
  to *obtain* a token to store in OpenBao.
- `gh auth switch` has no lasting effect. `user:` in the rendered file decides
  the active account, and it is currently `ErikBPF` - an account with **no access
  to `nstechhub` repositories**. That is why an unpinned `gh` command here can
  return 404 for a repo that exists.
- `gh auth status` reflects the rendered file, not anything you did by hand.

## Rotating a token

1. Obtain a token for the account you are rotating. Either:
   - `gh auth login -h github.com -s workflow`, then
     `gh auth token --user <erikbogado-nstech|ErikBPF>`; or
   - a fine-grained PAT with **Contents**, **Pull requests** and **Workflows**
     set to *Read and write*. A PAT is the durable choice: it has no OAuth scope
     set for a re-render to strip.
2. Write it to `erik-github-token.secrets.json` (gitignored; mode 0600) as either
   a bare token or `{"token": "..."}`.
3. Run the rotation. It normalises the token, checks it against GitHub and
   **refuses one that lacks `workflow`**; then prints the privileged commands,
   because writing OpenBao needs your token:

   ```
   just rotate-erik-github-token                 # field "work" (erikbogado-nstech), the default
   just rotate-erik-github-token personal        # field "personal" (ErikBPF)
   ```

   It copies the bare token to `$XDG_RUNTIME_DIR/erik-github-token` (mode 0600)
   so the printed `bao kv patch secret/users/erik/github <account>=@<path>` sends
   the value from a file, never from argv. Then:

   ```
   bao kv patch secret/users/erik/github work=@$XDG_RUNTIME_DIR/erik-github-token
   systemctl --user restart erik-vault-agent
   rm -f $XDG_RUNTIME_DIR/erik-github-token
   ```

   `kv patch` merges, so the sibling field (`personal`/`work`) survives.
4. Verify from a **new** shell: `gh auth status` should show the rotated account,
   and `gh api repos/nstechhub/dataplatform-arrow --jq .full_name` should resolve
   rather than 404.

## Changing the default account

`user:` in the template is `ErikBPF`. Changing it to `erikbogado-nstech` makes the
org-capable account the default for every session on the host, and the top-level
`oauth_token:` must move with it (they are read together). That is a deliberate
decision - it changes the identity every agent session on this host pushes as -
so it is documented here rather than bundled with a token rotation.

## Why this file exists

The tokens were previously written into OpenBao by hand, with no procedure in the
repo and no check that they carried the scopes the CI needed. This guide and
`just rotate-erik-github-token` are the missing half.
