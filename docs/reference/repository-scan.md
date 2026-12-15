# Offline repository observation

**Status:** Opt-in local command. No workflows, timers, alerts or repository settings change.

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
This local classification leaves CI, ClamAV and all scanned bytes unchanged.

Inspect outcome and findings separately. A complete ClamAV scan can have
findings. Only complete results populate last_complete (Unix seconds).
An unchanged delta supplies no new scan timestamp. Keep prior complete
receipts independently. An absent receipt needs an external schedule to
identify a missed run. Operational failures report error without exposing
scanner output. Exit status does not gate merges. Stop invoking to roll back.

Run `pytest -q tests/repository-scan` for disposable Git fixtures and a
scanner double. These fixtures do not prove deployed scanner coverage.
