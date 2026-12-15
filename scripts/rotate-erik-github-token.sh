#!/usr/bin/env bash
# Prepare a rotation of Erik's GitHub CLI token in OpenBao.
#
# ~/.config/gh/hosts.yml is RENDERED by erik-vault-agent.service from
# secret/users/erik/github, so that OpenBao path is the only place a gh token
# persists on this host. Any OAuth scope the tooling needs - `workflow`, to push
# a file under .github/workflows/ - must be on the token stored there. An
# interactive `gh auth refresh -s workflow` writes hosts.yml and is overwritten
# at the agent's next render; it cannot make the scope stick.
#
# This script does the part that needs no privilege: it normalises the token,
# checks it against GitHub, and REFUSES one that lacks `workflow`. It then prints
# the `bao kv patch` line to run, because writing OpenBao needs the operator's
# token - the same shape as scripts/pr-review/make-app-credential.sh.
#
# Usage:
#   rotate-erik-github-token.sh [account] [token-file]
#     account     "work" (erikbogado-nstech) or "personal" (ErikBPF).
#                 Default: work.
#     token-file  File holding the new token, either bare or as JSON
#                 ({"token": "..."} or a bare JSON string). Default:
#                 erik-github-token.secrets.json in the repo root.
#
# Obtaining the token: `gh auth login -h github.com -s workflow`, then
# `gh auth token --user <account>`; or a fine-grained PAT with Contents /
# Pull requests / Workflows = Read and write. A PAT is the durable choice: it
# has no OAuth scope set for a re-render to strip.
set -euo pipefail
umask 077

account=${1:-work}
token_file=${2:-erik-github-token.secrets.json}

case $account in
  work | personal) ;;
  *)
    echo "account must be 'work' or 'personal' (got '$account')" >&2
    exit 2
    ;;
esac

[[ -f $token_file ]] || {
  echo "token file not found: $token_file" >&2
  exit 1
}

runtime_dir=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
[[ -d $runtime_dir ]] || {
  echo "runtime dir not found: $runtime_dir" >&2
  exit 1
}
normalised=$runtime_dir/erik-github-token
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
chmod 700 "$tmp"

# Accept a bare token or a JSON handoff, without echoing it.
python3 - "$token_file" >"$normalised" <<'PY'
import json, pathlib, sys
raw = pathlib.Path(sys.argv[1]).read_text().strip()
try:
    value = json.loads(raw)
except Exception:
    value = raw
if isinstance(value, dict):
    value = value.get("token") or value.get("github_token") or ""
sys.stdout.write(value if isinstance(value, str) else "")
PY
chmod 600 "$normalised"
[[ -s $normalised ]] || {
  echo "no token found in $token_file" >&2
  exit 1
}

# Header in a file: the token never reaches an argv (visible in ps/proc).
printf 'Authorization: token %s\n' "$(cat "$normalised")" >"$tmp/hdr"
chmod 600 "$tmp/hdr"

login=$(curl -sS -H @"$tmp/hdr" https://api.github.com/user | jq -r '.login // ""')
[[ -n $login && $login != null ]] || {
  echo "GitHub rejected the token in $token_file" >&2
  exit 1
}

scopes=$(
  curl -sS -o /dev/null -D - -H @"$tmp/hdr" https://api.github.com/user |
    tr -d '\r' | awk 'tolower($1) == "x-oauth-scopes:" { sub(/^[^:]*: */, ""); print }'
)

# The point of this rotation is a token that can push workflow files. Refuse
# anything else here rather than install one that fails later, in CI, far from
# the cause.
if [[ ", ${scopes}," != *", workflow,"* ]]; then
  echo "token for '$login' lacks the 'workflow' scope (has: ${scopes:-none})" >&2
  echo "grant it first, e.g. gh auth login -h github.com -s workflow" >&2
  rm -f -- "$normalised"
  exit 1
fi

echo "token identity: $login"
echo "token scopes:   ${scopes:-none}"
echo "normalised token written to: $normalised (mode 0600)"
echo
echo "Run these, with BAO_ADDR/BAO_TOKEN exported (see docs/guides/break-glass.md):"
echo "  1. bao kv patch secret/users/erik/github ${account}=@${normalised}"
echo "     ('kv patch' merges, so the sibling field survives)"
echo "  2. systemctl --user restart erik-vault-agent"
echo "  3. rm -f ${normalised}"
echo "  4. in a NEW shell: gh auth status && gh api repos/nstechhub/dataplatform-arrow --jq .full_name"
echo
echo "To roll back: KV v2 keeps versions, so the previous value is at"
echo "  bao kv get -version=<n-1> -field=${account} secret/users/erik/github"
echo "Patch it back the same way; this write did not destroy it."
