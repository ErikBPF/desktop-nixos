# Kepler snapshot storage and wear monitoring

**Status:** Off-host preservation verified on 2026-12-23. Deployment pending.

## Outcome

[Scope](behavior.md) and [verification plan](test-contract.md) cover the
control-plane snapshot race and storage observability. On the December 22 boot,
virtiofsd for cp-1 started at 18:56:05 BRT. The bulk mount arrived at 18:56:12.
All three live share roots resolved to the boot filesystem. A host lookup at
the configured path instead saw older files on ZFS.

The December 23 09:00 scheduled snapshots and shared recovery material were
encrypted before transfer to Endeavour. All three ciphertext checksums matched.
The archives decrypted, contained matching tokens and passed separate offline
etcdutl 3.6.14 restores at revisions 80025561, 80025546 and 80025559.
Validation never started an etcd server. Application recovery and K3s bootstrap
remain untested. See [recovery precautions](../../reference/kepler-etcd-member-recovery.md).

## Changes and verification

The [host contract](../../../modules/hosts/kepler/kepler-storage.feature)
requires each control-plane exporter to wait for the bulk mount and verify
the exact ZFS dataset before preparing its own private directory. Workers
and cluster token creation remain independent of snapshot provisioning.
The five-minute collector compares each sandbox root with its intended
share and reads the newest nonempty scheduled snapshot's filename timestamp.
Freshness cannot establish database integrity.

The initial Nix assertion failed on missing share guards. The Python tests
identified the absent collector, then reproduced a false fresh result after
copying an old file. The revised checks passed. A temporary textfile from
the live collector detected all three wrong roots and exported four SMART
measurements for each of six Kingston A400s. The disk label uses the last
eight characters of its persistent identifier. The Toshiba reports different
attributes. Do not infer equivalent NAND writes from its LBA counter.

On the GitOps side, the missing-rule assertion failed before implementation.
Promtool exercises the Grafana expressions against healthy, stale, absent,
misdirected and frozen inputs, both latency limits and repeated elections.
The alert defaults allow three hours beyond the twelve-hour snapshot interval.
WAL and backend p99 warnings use 10 and 25 ms for ten minutes. Two leader
changes within fifteen minutes trigger a warning without a pending delay.

## Independent review and limits

Review found that a copied file could reset apparent freshness. A failing
fixture confirmed it. The collector now rejects partial names and future
timestamps. The alert tests distinguish 15 ms WAL and backend observations
and check pending durations. The evaluated host guard, six Python tests,
`just check-fast` with Alejandra 5, GitOps `just test` and the coordination
suite passed. Both latency conditions held on all three members at sampling.
Live Grafana delivery and post-boot placement remain unverified.
The feature files express the contracts. Nix, pytest and promtool exercise
their cases directly without a Gherkin runner.

## Rollout and recovery

Before rollout, verify current encrypted recovery copies, quorum and bulk
availability. A missing bulk dataset blocks every new control-plane share.
Keep running members up while restoring storage. Do not restart all guests
together. Use a reviewed host rollout that reopens one member’s share
at a time. Confirm quorum, backing and a new snapshot on the intended
dataset before proceeding.
The approved GitOps merge enables alerts ahead of host deployment. Expect
a missing-collector alert until Alloy ingests all three members. Existing shares
retain their original roots until reopened. On regression stop the rollout,
restore the last working configuration through the owner workflow and
verify the actual share roots again. Retain the encrypted copies.

## Review follow-up, December 28

Review of ce3d976 found that the owner of /bulk could rename the checked
directory before virtiofsd opened it. A disposable mount namespace reproduced
the redirected export. Each control-plane service now bind-mounts its open
directory descriptor under a root-owned runtime directory and executes the
runner in the same private namespace. The replacement test verifies the
original receives the write and the substitute stays empty. Both the host
unit and matching guest runner must be updated together. Existing guests
still need a supervised rollout.

The follow-up collector test replaced the share after identity comparison.
The original probe returned timestamp 456 from the replacement. Opening the
export once and scanning via its descriptor returned the original 123.

Two additional regressions failed before the final mount and pruning fixes.
A mismatched mount ID allowed directory creation on the wrong mount. A
snapshot pruned between listing and stat erased the valid backing result
and remaining timestamp. Preparation now checks the open mount ID before
creation and validates each child against that mount. Collection skips the
pruned entry. All nine Python tests and the isolated export test passed.

The same-mount replacement test exposed a further startup risk. Kepler's
existing root-owned 0700 base on bulk-pool/data was object 163840 on
2026-12-28. All three member directories also existed with mode 0700.
Startup now verifies the base object and private directories without
creating or chmodding them. The substitution test failed before this change
and passed afterward. If a restore changes the object, keep the share
stopped, verify the restored dataset, directories and snapshot contents,
then review the new BASE_INODE in _storage.py before restarting.

A replacement before the first root comparison also reproduced a false
healthy result with timestamp 456. Collection now keeps the validated node
open through root comparison and scanning. The regression returned (0, 0)
and all eleven Python tests passed. A read-only Kepler probe validated
all three intended directories and found zero matching live exports.
