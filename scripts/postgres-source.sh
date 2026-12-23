#!/usr/bin/env bash
# Reuse the backup client's current credentials without placing URLs in argv.
set -euo pipefail
RESTIC_FROM_REPOSITORY=$(docker exec restic-discovery printenv RESTIC_REPOSITORY)
RESTIC_FROM_PASSWORD=$(docker exec restic-discovery printenv RESTIC_PASSWORD)
export RESTIC_FROM_REPOSITORY RESTIC_FROM_PASSWORD
