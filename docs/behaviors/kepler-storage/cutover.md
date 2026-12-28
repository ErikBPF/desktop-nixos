# Kepler VM cutover

> lets do the disk block change and the 1cp. for cleaning we can to all on bulk but the restic one. For fast we can remove everything but unmounted dataset

Keep the cp-1 identity, token, worker images and API VIP. Use a fresh ZFS
dataset with 16 KiB records and preserve the unmounted historical datasets.
The host owns membership, disks and startup. GitOps owns monitoring.
The scenarios in modules/hosts/kepler/kepler-storage.feature are checked by
tests/kepler-fast-state/storage.nix and tests/kepler-k3s-identity. Require
a successful snapshot restore check and cold rollback copies before promotion.

## Deployment and recovery

Create fast-pool/kepler-vms16 with a legacy mountpoint, lz4 compression
and 16 KiB records. Seed sparse copies from a snapshot. Verify all three
members agree at one revision, restore a fresh etcd snapshot offline and
verify a separate encrypted copy with the server token. Fence installers
and guests, place cp-1 in maintenance, shut down the workers and then
the servers. Hold a cold snapshot of fast-pool/data. Finish copying
changed blocks and compare each image byte for byte while stopped.
Preserve the old directory outside the mount and keep both peers fenced.

Stage the boot profile only after verifying the mount and all four images.
On the copied cp-1 with K3s stopped, run the K3s membership reset once
without a restore path. Require the reset success message. Remove the
maintenance marker and start K3s and its manifest reconciler. Check the
kube-system UID, one healthy member, the API proxy and a new snapshot
before admitting workers. Verify PV and PVC identities and workload
readiness. Remove only the retired Node objects after checking placement.
Roll out the matching GitOps monitoring and egress changes.

Before independent writes resume, recovery requires stopping all guests,
unmounting the new dataset, restoring the entire old directory and selecting
the prior generation together. Never mix memberships. After writes resume,
recover the single member from fresh backups and reconcile workload state
before considering a full rollback. Loss of cp-1 takes the API offline.

## Checks

The previous topology failed the four-guest assertion and old identity
expectations. Review found the database-only guard missed a missing WAL.
The added WAL assertion failed before the guard changed. Validate with
the storage, bootstrap maintenance and reproduction Nix evaluations,
the private mount namespace share check and Kepler pytest suites.
Live recovery, boot and write volume require separate observations.

Review of the first build identified a dependency across otherwise
independent images. The per-instance dependency assertion failed on the
shared gate and passed after isolating each check. In a private mount
namespace the built cp-1 check accepted its migrated disk while w-3 was
absent and rejected the original mount and a foreign image. The w-3
check rejected the absent image. The load balancer contract now checks
the one API target at both tested worker counts. All 32 focused tests
and the new host build passed.

A second review identified symlinked guest directories and hard-linked
images as ways two VMs could open one writable file. The evaluated guard
accepted each case before its corresponding repair. Both are now rejected.
The rebuilt system and all 33 focused tests passed.

For future expansion only, authorize a new worker and run
`sudo bash scripts/kepler-new-worker.sh w-4` on Kepler before deploying
the higher count. This is a manual step for new names through w-9 (the
single-digit MAC suffix limit). Never use it for recovery. Existing guest
directories, including those missing an image, must be investigated.
The missing provisioning assertion failed before adding this path.
The failed-format case exposed a directory left behind on retry.
Provisioning now stages the new disk privately, cleans up a failed format
and publishes only on success. The retry test passed, as did a real
ext4 format on disposable tmpfs with the mount identity simulated.
