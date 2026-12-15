#!/usr/bin/env bash
# Prepare a GitHub.com OAuth-scoped token for a manual OpenBao KV patch.
# See docs/guides/github-cli-config.md. No privileged write occurs here.
set +x
set -euo pipefail
umask 077

verify=false
if [[ ${1:-} == --verify ]]; then
  verify=true
  shift
fi
account=${1:-work}
case $account in
  work) expected=erikbogado-nstech ;;
  personal) expected=ErikBPF ;;
  *) echo "account must be 'work' or 'personal'" >&2; exit 2 ;;
esac

if $verify; then
  pending=${2:?provide the pending rotation file}
  cd "$HOME"
  unset GH_TOKEN GITHUB_TOKEN GH_DEBUG GH_HOST DIRENV_IN_ENVRC DIRENV_FILE
  export GH_CONFIG_DIR="$HOME/.config/gh"
  shared=$(gh auth token --hostname github.com --user "$expected" --no-refresh)
  # Project commands use the active entry in a separately rendered file.
  project=$(GH_CONFIG_DIR="$HOME/.config/gh-$account" gh auth token --hostname github.com --no-refresh)
  if [[ -z $shared || $project != "$shared" ]] || ! printf '%s' "$shared" | cmp -s - "$pending"; then
    echo "The rendered credential for $expected does not match the pending rotation." >&2
    exit 1
  fi
  export GH_TOKEN="$shared"
  login=$(gh api user --hostname github.com --jq .login)
  [[ ${login,,} == "${expected,,}" ]] || { echo "Unexpected GitHub login." >&2; exit 1; }
  if [[ $account == work ]]; then
    gh api repos/nstechhub/dataplatform-arrow --hostname github.com --jq .full_name
  fi
  echo "Verified $expected"
  exit 0
fi

token_file=${2:-erik-github-token.secrets.json}
if [[ ! -f $token_file || -L $token_file || ! -O $token_file || $(stat -c %a -- "$token_file") != 600 ]]; then
  echo "Provide a regular token file owned by you with mode 0600." >&2
  exit 1
fi

runtime_dir=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
pending=$(mktemp "$runtime_dir/erik-github-token.$account.XXXXXXXX")
trap 'rm -f -- "$pending" "$pending.headers"' EXIT

# Keep the credential out of process arguments and reject injected header lines.
python3 - "$token_file" >"$pending" <<'PY'
import json, pathlib, sys
raw = pathlib.Path(sys.argv[1]).read_text().strip()
try:
    value = json.loads(raw)
except json.JSONDecodeError:
    value = raw
if isinstance(value, dict):
    value = value.get("token") or value.get("github_token")
if not isinstance(value, str) or not value or not value.isascii() or not value.isprintable() or " " in value:
    sys.exit("Expected one GitHub token.")
sys.stdout.write(value)
PY

# Use one response for both identity and scope. Ignore local curl trace settings.
github() {
  printf 'Authorization: token %s\n' "$(<"$pending")" | curl -qfsS -H @- "$@"
}
login=$(github -D "$pending.headers" https://api.github.com/user | jq -r '.login // ""')
if [[ ${login,,} != "${expected,,}" ]]; then
  echo "Expected a token for $expected." >&2
  exit 1
fi
if ! grep -Eiq '^x-oauth-scopes:([[:space:]]*[^,]+,)*[[:space:]]*workflow[[:space:]]*(,|$)' "$pending.headers"; then
  echo "Expected an OAuth-scoped credential with workflow for $expected." >&2
  exit 1
fi
rm -f -- "$pending.headers"

if [[ $account == work ]]; then
  status=$(github -o /dev/null -w '%{http_code}' https://api.github.com/repos/nstechhub/dataplatform-arrow)
  if [[ $status != 200 ]]; then
    echo "Cannot verify work repository access." >&2
    exit 1
  fi
fi

echo "Validated $expected. Run the privileged patch manually, then verify the render."
printf 'bao kv patch secret/users/erik/github %s=@%q\n' "$account" "$pending"
echo 'systemctl --user restart erik-vault-agent'
printf 'bash scripts/rotate-erik-github-token.sh --verify %s %q\n' "$account" "$pending"
echo "After successful verification, remove the pending file and your original handoff."
printf 'rm -f -- %q\n' "$pending"
trap - EXIT
