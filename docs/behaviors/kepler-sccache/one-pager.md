# Rust builds from Kepler

**Status:** The distributed pool is live. The Kepler default has been tested
with the built wrapper in an isolated session. Host activation is separate.

## Outcome

After activation and a new login, ordinary Cargo projects on Kepler use
Orion and Apollo for eligible compiler work. The default is four jobs per
Cargo process with incremental compilation off. This is not a host CPU cap.
Linking, build scripts, test execution and Nix builds retain their own
placement. The explicit `cargo offload` command still checks for a worker
before starting. A worker failure can still cause local compilation.

For a private project or a build that needs custom environment variables,
set `RUSTC_WRAPPER=` before starting Cargo, for example
`RUSTC_WRAPPER= cargo test`. This bypasses the configured wrapper and its
shared cache. A project that independently invokes a cache needs its own
override. For an entire shell use `export RUSTC_WRAPPER=`.

## Trust and resources

Workers receive compiler inputs and a limited set of compiler variables.
The shared cache is readable on the tailnet. Generated source, flags and
package metadata may themselves contain sensitive material. Choose local
mode before building such projects. Rust tests and targets with Cargo
`rustc-env` build instructions compile locally to retain their environment.
Other custom variables read with `env!` or `option_env!` may be absent.

The [compiler wrapper](../../../modules/services/_sccache-compiler.sh) packages
the selected Nix GCC wrapper and its store dependencies under the user runtime
directory. Concurrent C and C++ jobs share one archive per store hash. The
GCC 15.3 fixture used about 140 MiB. The compiler archive contains no client
configuration. Each compiling client keeps a private override until it exits.
Unrecognized compiler names, native compilers outside the Nix GCC wrapper
closure and builds with custom native search paths run locally. Native
compiles with `SOURCE_DATE_EPOCH` also stay local because sccache 0.21
strips that setting. This includes the Aster shell tested here. Its Rust
libraries can still run remotely. Preserve the epoch for reproducible builds.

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
To recover, clear `RUSTC_WRAPPER` and follow the rollout guide for daemon
shutdown between builds. The existing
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

## Default build verification, 2026-12-23

At `2a4365d5` ordinary Cargo used the cache-only daemon. An isolated C
compile reported one distribution failure because `ldd` could not inspect
the Nix shell script. The evaluated wrapper assertion also failed before
implementation. The first Nix change introduced a recursive dependency
on session variables. Moving the endpoint lookup to the explicit launcher
fixed evaluation. Review caught stale socket files, build-script variables
and a broad package-variable prefix. Tests reproduced the environment
issues before the fixes.

In the Aster development shell, a disposable offline Cargo project with
the candidate login variables reported one remote Rust compile, then one
cache hit in an empty target directory. Parallel C and C++ compiles reached
different workers. After stopping the native daemon, a real cc-rs build
started it again and reported a remote C compile. All three client reports
showed zero distribution failures. The local-only build saw its private
canary. These results cover the fixture, not the entire Aster dependency
graph, a production login or a guaranteed speedup.

## PR #676 review

The review of `db380c6c` identified three gaps. All three new Bats cases
failed on that revision. A nested workspace wrapper now runs locally with
the original arguments and generated settings. Profile symlinks resolve
to the GCC store closure while preserving the requested compiler alias.
Every native client retains its own mode-0600 override until exit, so
daemon startup no longer depends on a separate liveness probe. The test
checks cleanup for both success and compiler failure.

Nine Bats and six Python tests passed, along with ShellCheck and
`just check-fast`. With sccache 0.21.0, a disposable Cargo build used a
profile link for C, ran C++ concurrently and preserved a generated value
through a workspace wrapper. After native daemon shutdown, cc-rs recorded
a remote compile. The fixture reported zero distribution failures.

The follow-up review at `642a2dd5` found two more cases. Tests for both
failed on that revision. Cargo integration targets with binary paths now
stay local even without `--test`. A disposable `harness = false` target
read the path of a hyphenated package binary and ran successfully. A
failing store query that produced partial output now runs the original
compiler with its arguments intact. It leaves no published or temporary
archive. Preparation failures allow fallback, while a compiler error
still propagates unchanged. All eleven Bats tests passed.

At `b65f7aba`, the next three regression assertions failed. Library-only
integration targets can lack both a test flag and package binaries. Cargo's
temporary-directory marker now keeps these targets local. The rustup proxy
is resolved in the original environment, and explicit offload preserves the
toolchain selection for Cargo. All fourteen Bats tests passed. A disposable
library-only integration test read its temporary directory at compile time.
A separate offline build with rustup 1.29.3 selected a linked Rust 1.98.1
toolchain in a temporary rustup home without a default toolchain.

Review at `90e5fa18` identified renamed compilers and native SDK search
paths. Three new tests failed before the fix. The wrapper now selects
known drivers before filtering. Explicit offload retains the project
compiler choice and native search paths for local build scripts. All
seventeen Bats tests passed. In the disposable development shell, real
C and C++ compiles found a fixture header using only the supplied paths,
and a renamed Rust driver compiled a generated setting. Ordinary compiler
probes continued to record worker successes without distribution failures.

At `9b383e04` a synthetic Nix wrapper lost the build epoch, and the explicit
launcher lost native driver choices. The two new cases passed after keeping
pinned native builds local and retaining compiler choices for Cargo build
scripts, including hyphenated and normalized target triples. The fixture
compiled `char stamp[] = __DATE__ " " __TIME__;` with epochs 1234567890
and 0. The C and C++ object files contained the expected UTC date and
time. With the epoch absent, the separate native worker probes still
succeeded. All nineteen Bats cases passed.

At `610a8a16`, the offload launcher passed both `CC_local_note` and
`ARFLAGS_private_note` canaries to Cargo. The launcher now checks suffixes
against the selected compiler's `--print target-list` and cc-rs normalized
spellings. The twentieth Bats case passed. A disposable path dependency's
build script under the packaged `cargo offload build --offline` saw both
forms of the x86_64 Linux override and neither canary. This checks environment
filtering, not isolation from untrusted build scripts. For custom targets
outside the Rust list, use a generic driver override or ordinary Cargo.

At `51cfb067` two Bats checks failed. The explicit launcher started Cargo
after a failed target probe, and Rust lost its native linker search path.
Direct rustc linked a fixture provided only through LIBRARY_PATH, while
the wrapped link failed with `cannot find -lkepler_fixture`. Both binaries
linked and ran with the rebuilt wrapper. Rust invocations with custom GCC
search paths now stay local. Explicit offload stops before Cargo on failed
or empty target discovery. Set RUSTC for a compiler configured only through
Cargo. The 22 Bats cases, path dependency probe and pool smoke passed.

At `6a8eb220`, two Bats tests reproduced missing Nix flags and an empty
archive after an inherited tar exclusion. Passing flags alone still failed
a real header lookup. Kepler's GCC and binutils wrappers also need the
x86_64 host selectors to apply those flags. With the selectors retained,
a dependency under packaged explicit offload compiled, linked and ran a C
fixture with a header and library supplied only through Nix flags. Archive
creation ignores TAR_OPTIONS and GZIP. All 24 Bats cases and the worker
smoke passed. The selector check covers Kepler's native host only.

At `e241178b` two Bats tests failed for an absent Cargo report and a cc
alias pointing to g++. The wrapper now falls back locally on unavailable
build reports or mismatched executable identity. The Nix shell tests use
its real GCC wrapper for alias identity and failed-query compilation.
A disposable Cargo links override supplied an env! value without executing
its build script. The binary ran successfully. All 26 Bats cases and the
worker smoke passed, including distribution through a matching cc alias.

CI run 51412459965 exposed an undeclared fixture dependency at `f1348a9f`.
Kepler supplied a Nix compiler through the host PATH. The repository shell
alone provided neither cc nor flock. With mkShell and util-linux,
`nix develop -i -k HOME -c bats tests/sccache-security/offload.bats` passed
all 26 cases using the pinned GCC 16.2 wrapper. This changes the development
shell, not the system compiler.

At `43e96ed7`, the native hardening test failed. Both launchers now
preserve Nix hardening settings, and native drivers run locally when either
setting is present. The isolated shell passed 27 Bats tests including a
comparison against direct GCC with stack protection selected. The Rust
probe still ran remotely in Aster's shell. Native worker probes ran only
after clearing hardening and timestamp settings in the disposable fixture.
Do not remove project settings to make a build eligible.

At `30747699`, wrapped Cargo rejected a never_type feature probe that
direct rustc accepted with RUSTC_BOOTSTRAP=1. The new Bats test failed too.
With explicit policy preserved locally, direct rustc, regular Cargo and
explicit offload all rejected the probe with -1 (E0554) and accepted it
with 1. Each Cargo run used a separate target directory. This tested the
installed Rust toolchain only. All 28 isolated Bats cases and the worker
smoke passed.

At `4159b4f3` the wrapper failed a native link test and a Rust binary
lost the only search path to libkepler_fixture.a. Additional GCC and
binutils controls from the installed wrappers' nix-support/add-flags.sh
now select local execution. Both Cargo paths and direct rustc linked
and ran with NIX_CFLAGS_LINK or NIX_LDFLAGS_BEFORE as the sole library
path. The 29 isolated Bats tests and worker smoke passed. The link fixture
exercises those two flags, not all possible linker policies.

At `f4cb44f7`, explicit offload lost CC_SHELL_ESCAPED_FLAGS and split
a quoted CFLAGS include path. Regular Cargo found only.h and explicit
offload did not. The launcher now distinguishes named cc-rs controls
from target overrides, including CPPFLAGS and ranlib selection. With
cc-rs 1.13.0 both builds found the header and ran in separate target
directories. All 30 isolated Bats cases passed, including the unrelated
variable exclusions.
