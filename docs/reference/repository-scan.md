# Offline repository observation

**Status:** Local commands with an optional Kepler user schedule. No changes to repository workflows or alerts.

Use a trusted desktop-nixos checkout and pre-fetched local Git mirror with trusted
configuration. Keep the caller's PATH restricted to trusted Nix tools including
Git, Bubblewrap, ClamAV and Gitleaks. Run unprivileged. Use a separate trusted
read-only directory with standard main, daily and bytecode definitions. Supply
the root of the mirror or worktree, a full commit hash and one label from desktop-nixos, servarr, homelab-iac or
homelab-gitops. Subdirectories return an error before staging. Keep JSON private.

```sh
python3 -IB scripts/repository-scan.py servarr "$mirror" "$revision" --database "$db"
python3 -IB scripts/repository-scan.py servarr "$mirror" "$revision" --database "$db" --base "$last_complete_revision"
python3 -IB scripts/repository-scan.py servarr "$mirror" "$revision" --gitleaks
python3 -IB scripts/repository-scan.py servarr "$mirror" "$revision" --history
```

Use the first form for weekly snapshots. The second covers all changed eligible
files, including binaries and archives, for PRs or nightly deltas. Missing or
divergent baselines trigger full coverage. Git reads committed objects without
checkout or lazy fetching. The private staging directory contains one numbered
copy per unique eligible nonempty blob. Scanners see it read-only inside a
network-isolated namespace. No target code runs. Only use approved mirrors.
Path filtering cannot identify sensitive bytes hidden under unrelated names.

Symlinks, submodules, sensitive names, caches and empty files are counted
exclusions. LFS pointers, limits, encrypted archives, missing file results and
definitions older than four days make ClamAV coverage partial. The threshold
matches the fleet's CDN allowance. Limits are 32 MiB per file, 256 MiB staged,
20,000 blobs, 128 MiB expanded per archive, 1,000 members, 12 levels, 600 seconds,
3 GiB address space per process and 4 MiB scanner output.

Use `--gitleaks` for a snapshot or `--history` for all eligible versions
reachable from a revision. Only ClamAV needs a database. Both Gitleaks modes
omit commit messages and original paths. They always report partial coverage
on success because directory mode cannot confirm per-file coverage. Shallow
history returns error. Keep `scripts/gitleaks-metadata.tmpl` beside the runner.

`matches` counts all detections and `reviewed` counts exact false positives.
`findings` is one if any unreviewed matches remain, zero otherwise. A missing
count indicates unavailable evidence. The template passes only a numbered
file, rule and coordinates to the runner. No matched text enters the report.

At Servarr revision `f4fc4f7`, Gitleaks 8.30.1 matched two pairs of PEM
delimiter strings in each Cosmo 1.1–1.5 image and a local Podman image name
in the Orion benchmark. Delimiter-only controls reproduced both firmware hits.
Changing the image name in a disposable copy removed the benchmark hit.
Only these exact SHA-256 digests, rules and spans qualify for review credit
under the Servarr label. Changed bytes or positions require fresh review.
The [snapshot review](../behaviors/security-observation/snapshot-review.md)
records eight further exact matches from December 17. Review credit applies
to the identical blob and span in history too. It never transfers to an
edited version of the file. This local classification leaves CI, ClamAV and
all scanned bytes unchanged.

[Historical review](../behaviors/security-observation/history-review.md) adds
credit only in history mode. A reviewed historical blob returning to a daily
snapshot is still evaluated under the snapshot rules.

Inspect outcome and findings separately. A complete ClamAV scan can have
findings. Only complete results populate last_complete (Unix seconds).
An unchanged delta supplies no new scan timestamp. Keep prior complete
receipts independently. An absent receipt needs an external schedule to
identify a missed run. Operational failures report error without exposing
scanner output. Exit status does not gate merges. Stop invoking to roll back.

Run `pytest -q tests/repository-scan` for disposable Git fixtures and a
scanner double. These fixtures do not prove deployed scanner coverage.

## Kepler recurring reports

Kepler's optional user timers pass `--refresh-public` to the coordinator.
Before each scan, a separate Git process fetches main anonymously over HTTPS for
desktop-nixos, homelab-iac and homelab-gitops. It uses private repositories
under `~/.local/state/repository-observation/public/<cadence>/` without
checking out files. Keep the state directory and its Git configuration trusted.
Only the account running this service should have write access. Treat the
cached Git object stores as sensitive even though their upstreams are public.

A Git fetch returning nonzero can retry twice after five and fifteen seconds.
All attempts share the 150-second fetch budget. Local launch failures,
initialization failures and timeouts stop immediately. Check `remote` for the
final result. Optional `fetch_attempts` and `last_fetch_error` retain the attempt
count and last failure category even on recovery. Git stderr stays discarded.

Every scanner invocation remains offline and pins one commit. A receipt with
`remote: fetched` records the main revision fetched during that run. On
failure the service still scans the pre-fetched local checkout if available,
marks the receipt `remote: failed` and exits unsuccessfully after attempting
all targets. Private Servarr uses only its local `origin/main` and reports
`remote: unknown`. It requires separate operator verification. No personal
GitHub credential is passed to the fetcher. Without the flag all targets
use pre-fetched refs under the supplied checkout root.

The private Gitleaks result includes one order-independent SHA-256 digest
of the unreviewed set, built from whole-blob digests, rule IDs and spans.
Each cadence retains its last comparable baseline through scanner errors,
failed public fetches and staging gaps. Only counts and numeric status or
timing data go to Alloy. The first comparable run establishes the baseline.
An increase or a different digest at the same positive count sets
`homelab_observation_change_timestamp_seconds`. An edit elsewhere in a matched
file can trigger review. Net decreases can conceal substitutions.

The daily job scans full snapshots with ClamAV and Gitleaks at 06:30 UTC.
It reads existing ClamAV definitions from `/fast/apps/clamav`. The Sunday
08:30 UTC job scans eligible history with Gitleaks. Both timers catch up after
downtime. Running the commands below explicitly opts the user into scheduling.
Build from a trusted revision of desktop-nixos and verify unit paths first.

```sh
state="$HOME/.local/state/repository-observation"
mkdir -p -m 700 "$state"
nix build --out-link "$state/package" --impure --expr '
  let f = builtins.getFlake (toString ./.);
  in import ./scripts/repository-observation.nix { inherit (f.nixosConfigurations.kepler) pkgs; }'
units="$state/package/lib/systemd/user"
SYSTEMD_UNIT_PATH="$units:" systemd-analyze --user verify \
  repository-observation@daily.service repository-observation-daily.timer \
  repository-observation-history.timer
systemctl --user link "$(realpath "$units/repository-observation@.service")"
systemctl --user enable --now "$(realpath "$units/repository-observation-daily.timer")" \
  "$(realpath "$units/repository-observation-history.timer")"
systemctl --user list-timers --all 'repository-observation*'
```

Keep the package link as a garbage collection root. For an upgrade disable
and unlink the old units first. Use `systemctl --user start repository-observation@daily.service`
to verify immediately. Use the `history` instance for the weekly check.

Inspect `*-daily.json` and `*-history.json` in the state directory. Compare
`finished` against the expected run time and check the unit result. An old
file may survive a timeout. The outer outcome `reported` means the scanners
returned usable evidence. Always inspect nested findings and coverage.
An error on one repository fails the job after the others are attempted.
Only a complete ClamAV result replaces that repository's `*-complete.json`.
No reports are sent externally.

To retire the schedule, disable both timers and remove the template link.
Confirm ownership of all links before removal. Preserve historical receipts.

```sh
systemctl --user disable --now repository-observation-daily.timer repository-observation-history.timer
systemctl --user stop repository-observation@daily.service repository-observation@history.service
systemctl --user disable repository-observation@.service
systemctl --user daemon-reload
```
