#!/usr/bin/env bash
# Run once on Kepler before deploying a new worker. Never repair a lost disk here.
set -euo pipefail
[[ $# == 1 && $1 =~ ^w-[4-9]$ ]]
root=/fast/microvms
test "$(findmnt -nro SOURCE -M "$root")" = fast-pool/kepler-vms16
test "$(zfs get -Hp -o value recordsize fast-pool/kepler-vms16)" = 16384
sudo -u microvm bash -eu -c '
  umask 077
  mkdir "$1"
  cd "$1"
  truncate -s 131072M root.img
  mkfs.ext4 root.img
' provision "$root/$1"
