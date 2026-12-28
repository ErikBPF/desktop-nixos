#!/usr/bin/env bash
# Run once on Kepler before deploying a new worker. Never repair a lost disk here.
set -euo pipefail
[[ $# == 1 && $1 =~ ^w-[4-9]$ ]]
root=/fast/microvms
test "$(findmnt -nro SOURCE -M "$root")" = fast-pool/kepler-vms16
test "$(zfs get -Hp -o value recordsize fast-pool/kepler-vms16)" = 16384
sudo -u microvm bash -seu -- "$root/$1" <<'PROVISION'
umask 077
test ! -e "$1" && test ! -L "$1" || exit 1
stage=$(mktemp -d "$1.new.XXXXXXXX")
trap 'if test -d "$stage"; then unlink "$stage/root.img" || true; rmdir "$stage"; fi' EXIT
truncate -s 131072M "$stage/root.img"
mkfs.ext4 "$stage/root.img"
mv -Tn "$stage" "$1"
test ! -d "$stage"
PROVISION
