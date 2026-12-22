# Rust builds from Kepler

**Status:** Orion and Apollo served distributed Rust builds on 2026-12-22.
Kepler is staged for the next maintenance boot.

## Outcome

Kepler already sends Nix derivations to Orion. During inspection it still ran
15 rustc processes and 16 linkers alongside six Kubernetes guests. Ordinary
Cargo sessions now use the existing WebDAV cache after a new login. All
three cache clients let nginx create directories on PUT. No project files,
Nix builder settings or cache writer permissions change.

After enrollment, run `cargo offload build` or `cargo offload test --workspace`
in a trusted project's development shell. The command starts a separate
sccache daemon, checks for a registered worker, disables incremental compilation
and defaults to four Cargo jobs to limit fallback pressure. Ordinary Cargo
keeps its incremental settings. Only eligible compiler work moves. Linking,
build scripts, tests and isolated container builds still run where invoked.
Worker failures after preflight can trigger local compilation.

## Trust and resources

sccache forwards compiler inputs and environment. The launcher drops inherited
shell credentials. Cargo configuration, project build scripts and generated
source can still supply secrets or private data. Use only projects approved
for both workers and the shared cache, whose reads are open to the tailnet.
Use ordinary Cargo with `RUSTC_WRAPPER=` for private builds. Dependencies
needing custom shell variables may also require local compilation.

Orion schedules jobs and runs a worker. Apollo runs a worker. Each root
overlay worker uses bubblewrap, a private 16 GiB tmpfs including a 4 GiB
toolchain cache, and lower CPU priority. Orion has 12 CPUs of quota and
48 GiB of memory, Apollo 16 and 96 GiB. Temporary files disappear on service
restart. Check Nix store headroom before adding Apollo, which had only
9.9 GiB free on root. Monitor Orion’s persistent WebDAV storage separately.

## Evidence and recovery

The first client assertion failed on the missing Kepler import at 3cf52d16.
An isolated Rust 1.98.1 compilation with sccache 0.19.0 and the rendered
nginx rules reproduced two misses and PROPFIND 405. With direct PUT, the
first compile wrote successfully and a new daemon restored the deleted
artifact on its first request. A synthetic scheduler confirmed the client
status format. Independent review identified scheduler daemonization,
credential rotation and local fallback risks. The scheduler now stays in
the foreground and rendered credential changes restart the affected units.

See the [contract](test-contract.md) and [rollout](rollout.md).
To recover, return to ordinary Cargo, stop the isolated daemon and revert
host enrollment before withdrawing distributed network access. The existing
WebDAV service and Nix builders remain independent.

## Shared cache rollout, 2026-12-21

The approved ACL plan from homelab-iac #233 changed one resource. The
post-apply plan was clean. Kepler generation 178 remains staged for the next
maintenance boot. Endeavour activated generation 251. Challenger was offline.

A real Cargo build against Orion exposed a second failure after the WebDAV
protocol fix. The first project saw two cache write errors. The nginx journal
reported a read-only filesystem, even though nginx owned the cache directory.
The service mount namespace confirmed that ProtectSystem=strict covered the
path. The new module test failed with an empty ReadWritePaths list.

Orion generation 82 grants nginx write access to the shared cache directory
and retains strict protection. The test now passes, as do the 38 HTTP checks,
six Python tests and two launcher tests. The dry activation showed an nginx
and Home Manager restart with no kernel change. The live service namespace
now mounts the directory read-write. Two disposable offline Cargo projects
using the staged Kepler settings produced two misses, then a shared dependency
hit and one miss after restarting the client daemon, with zero cache errors.
This verifies the shared cache independently of worker enrollment.

To recover from a cache service regression, revert the directory exception
through the Orion deployment path and bypass the wrapper until writes work.
Keep the existing cache objects.

## Worker enrollment, 2026-12-22

Orion generation 84 runs the scheduler and one worker. Apollo generation 46
runs the other worker. Each host has its own SOPS recipient verified against
the pinned SSH identity and the active SOPS import configuration. Each worker
JWT is bound to its own Tailscale address. The scheduler signing key stays on
Orion. The shared cache fix landed in desktop-nixos #667.

All three dry builds and deployment previews passed. A disposable client
on Kepler used its decrypted credential in a private memory-backed directory
with the repository launcher. A cold single-crate build ran on Orion. After
Apollo joined, a new 12-crate build reported ten successful compilations on
Orion and two on Apollo with zero distribution or cache errors. This proves
placement for these inputs. It does not measure general speedup.

Generation 179 is the default Kepler boot entry. The running system was
left untouched. After the maintenance reboot, verify the installed Cargo
subcommand in a fresh login using the [rollout checks](rollout.md).
