#!/usr/bin/env bash
set -euo pipefail
set +ax
unset candidate actual previous
umask 077

repo_root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
model=$repo_root/scripts/authentik-admin-token.py
store=${AUTHENTIK_SOPS_FILE:-$repo_root/secrets/sops/secrets.yaml}
[[ -f $store && ! -L $store ]] || { echo "Invalid SOPS store" >&2; exit 1; }
dir=$(dirname -- "$store")
exec 9>>"$dir/.secrets.yaml.harbor-publisher.lock"
flock -n 9 || { echo "Store busy" >&2; exit 1; }
tmp=$(mktemp -d "$dir/.authentik-rotation.XXXXXXXX")
trap 'rm -r -- "$tmp"' EXIT
cp "$store" "$tmp/original.yaml"
cp "$tmp/original.yaml" "$tmp/candidate.yaml"
field='["authentik_iac_token"]'
sops set --help | grep -- --value-stdin >/dev/null
require_ciphertext() {
  # Successful SOPS decryption alone also accepts an excluded plaintext field.
  python3 - "$1" 2>/dev/null <<'PYTHON'
import sys
import yaml

with open(sys.argv[1], "rb") as store:
    value = yaml.safe_load(store)["authentik_iac_token"]
if not (isinstance(value, str) and value.startswith("ENC[AES256_GCM,data:") and value.endswith(",type:str]")):
    sys.exit(1)
PYTHON
}
require_ciphertext "$tmp/original.yaml"
verify_manager() {
  [[ $1 =~ ^[[:graph:]]{32,4096}$ ]] || return 1
  printf 'Authorization: Bearer %s\n' "$1" |
    curl --disable --noproxy '*' --silent --fail --max-time 20 --header @- \
      https://authentik.homelab.pastelariadev.com/api/v3/core/users/me/ |
    jq -e '.user.username == "svc-homelab-iac-authentik-config-manager"' >/dev/null 2>&1
}
previous=$(sops --decrypt --extract "$field" "$tmp/original.yaml" 2>/dev/null)
verify_manager "$previous"

# After this boundary even a lost response can leave an occupied second slot.
trap 'echo "Stop. Reconcile both token slots and the encrypted store before retrying." >&2' ERR
candidate=$(kubectl --context homelab -n authentik exec -i \
  deployment/authentik-worker -c worker -- \
  env AUTHENTIK_TOKEN_ACTION=rotate-iac ak shell <"$model" 2>/dev/null |
  sed -n 's/^AUTHENTIK_IAC_TOKEN=//p' |
  jq -esr 'select(length == 1) | .[0].token | strings | select(test("^[!-~]{32,4096}$"))' 2>/dev/null)
[[ "$previous" != "$candidate" ]]
verify_manager "$candidate"
printf %s "$candidate" | jq -Rs . | sops set --value-stdin "$tmp/candidate.yaml" "$field" 2>/dev/null
require_ciphertext "$tmp/candidate.yaml"
actual=$(sops --decrypt --extract "$field" "$tmp/candidate.yaml" 2>/dev/null)
[[ -n $candidate && "$candidate" == "$actual" ]]
cmp -s "$store" "$tmp/original.yaml"
chmod 600 "$tmp/candidate.yaml"
mv -T "$tmp/candidate.yaml" "$store"
echo "Encrypted Authentik candidate staged. Previous token retained pending verification."
