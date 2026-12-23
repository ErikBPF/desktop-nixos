# Discovery PostgreSQL recovery

**Status:** Deployment and recovery checks are host-specific. A passing build does not establish the state of a disk.

The primary dump comes from Discovery's Ofelia job to Kepler. It includes every
PostgreSQL database, roles, and sensitive request history. Keep the entire stream
private. The [behavior contract](../behaviors/postgres-copies.feature) covers
independent encrypted copies and a disposable LiteLLM recovery.

| Target | Repository from Discovery | UTC schedule | Password file on Discovery |
| --- | --- | --- | --- |
| Media HDD | `/home/erik/vault/restic/postgres` | 03:15 daily | `/run/secrets/restic_postgres_media_password` |
| Orion projects SSD | `sftp:postgres-orion:/backup/repo` | 04:15 daily | `/run/secrets/restic_postgres_orion_password` |

Orion stores the repository at `/projects/restic-discovery/repo`. Its forced
SFTP command permits writes only inside the backup directory. The receiver
can read its Nix store and account database. The transport key can modify
previous backups. These copies do not provide immutable or offsite storage.

## Operation

Deploy Orion first. Confirm the correct UUID and subvolume, and the private
directory created by `postgres-backup-directory.service`. Deploy Discovery.
For a **new empty target only**, run `just postgres-recovery init-media` or
`just postgres-recovery init-orion`. This starts a job asynchronously.
Check its result on Discovery with `systemctl status postgres-init-media`
or `systemctl status postgres-init-orion`. If initialization succeeded
and transfer was interrupted, retry with `just postgres-recovery copy-media`
or `just postgres-recovery copy-orion`. Never initialize over an existing repo.

Daily copies require a recent source dump. In chronological order, check each
candidate's final chunks for the pg_dumpall cluster footer and require at least
80% of the largest previously accepted size in retained history. Skip invalid
history and fail if the newest dump is invalid. Only selected IDs are copied.
A footer alone cannot establish database integrity. Investigate a legitimate reduction before changing that threshold.
At 64 GiB repository size or below 80 GiB free, writes stop at the next admission
check. This is not a filesystem quota. No automated deletion runs here.
A full disk may require `restic --no-lock` for read-only recovery with no competing writers.

## Recovery proof

On Discovery, `just postgres-recovery rehearsal` starts the same job scheduled
for Saturday at 06:15 UTC. It streams only the LiteLLM section from the media
copy into a disposable PostgreSQL container with no network. It checks the
cluster footer, spend-log row count and at least 900 structurally paired
records among the latest 1,000 successful chat completions. It never imports
into the production service. Check `systemctl status postgres-rehearsal` and
the three task timestamps in `discovery_postgres_last_success_seconds`.

For disaster recovery, recover the relevant password from encrypted Sops
using an authorized recovery identity. Verify the repository from a trusted
machine with Restic snapshots and check before restoring into a new isolated
database. Keep the Sops recovery key independent of these disks. Do not
replace a running database or print dump contents. Keep credentials and
repositories when rolling back automation.

## Local checks

Run `bash tests/postgres-copies.sh` with Restic 0.20, jq and GNU coreutils.
Run `bash tests/postgres-rehearsal.sh` with Podman and a cached PostgreSQL
18 image. Run `nix eval --impure --raw --file tests/postgres-protection.nix`
for host wiring.

## Interrupted Orion transfer

If Discovery restarted during a transfer, first confirm that the repository
already has a config. Retry with `just postgres-recovery copy-orion`.
The transfer may finish with status 11 when Restic checks the repository.
Check the lock timestamp and PID in the unit journal. Proceed only if the
lock belongs to Discovery, predates its current boot, and no other client
uses the destination. Never force an unlock or reinitialize the repository.

Run this from the operator checkout. It uses the installed unit's Restic
version, holds the same job lock and lets Restic remove only stale locks.
The lock is also held during the media restore rehearsal. Wait for that
unit to finish if the command reports a busy lock.

```bash
ssh discovery 'bash -s' <<'SH'
set -euo pipefail
bin=$(systemctl show postgres-copy-orion.service -p Environment --value |
  tr ': ' '\n' | grep -Ex '/nix/store/[a-z0-9]{32}-restic-[0-9.]+/bin')
sudo -n flock -n /run/postgres-copies.lock "$bin/restic" \
  --repo sftp:postgres-orion:/backup/repo \
  --password-file /run/secrets/restic_postgres_orion_password unlock
SH
```

Run `just postgres-recovery copy-orion` again. Verify the service exits
successfully and the timestamp advances in Prometheus.
