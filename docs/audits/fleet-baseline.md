# Fleet baseline, 2026-12-20

At `40fafccb`, all eleven NixOS hosts in [fleet.json](../../fleet.json) evaluated offline for the fields below. Start with Archinaut for storage churn and Voyager for unnecessary x86 tooling. Both inherit the [shared package list](../../modules/packages/shared.nix) through [profile-base](../../modules/profiles/base.nix). The same configuration puts GCC, GDB, both Nix language servers and FFmpeg on the print host and adds Terraform, Minikube and ngrok to the backup receiver. Preserve SSH administration and the interactive shell. Check scripts and recovery procedures for tools they expect on PATH before moving packages.

## Host decisions

Packages count entries in `environment.systemPackages`, including duplicates and excluding separate Home Manager lists. Services count names in `systemd.services`, including inactive definitions. Neither counts running processes or measures resource use. Jobs and cores are the evaluated Nix defaults. A zero job limit disables local builds, while zero cores lets parallel builds use all available cores. Auto-upgrade reports only `system.autoUpgrade.enable`. Separate update paths and unit overrides can differ.

| Host | Packages | Services | Jobs / cores | Auto-upgrade | Recommended first check and reason |
| --- | ---: | ---: | --- | --- | --- |
| [Apollo](../../modules/hosts/apollo/default.nix) | 265 | 103 | 6 / 2 | off | Keep the remote development tools and explicit build limits. Compare interactive latency during concurrent builds and GPU inference before raising concurrency. |
| [Archinaut](../../modules/hosts/archinaut/default.nix) | 239 | 91 | auto / 0 | on | Pilot removing development and preview tools from the 1 GB print host. Compare weekly SD update bytes and preserve Klipper, Moonraker and Vector. |
| [Challenger](../../modules/hosts/challenger/default.nix) | 496 | 115 | auto / 0 | off | Remote builds are enabled while local jobs remain possible. Measure battery impact and offline operation before aligning with Endeavour. |
| [Discovery](../../modules/hosts/discovery/default.nix) | 284 | 156 | 0 / 1 | on | Audit service and backup scripts for implicit PATH dependencies before trimming tools. Retain remote builds and verify OpenBao, HAOS and restore checks. |
| [Endeavour](../../modules/hosts/endeavour/default.nix) | 502 | 131 | 0 / 1 | off | Move project-only tools to pinned shells after testing shell entry from a warm cache without the builder. Keep work VM and desktop launchers usable. |
| [Kepler](../../modules/hosts/kepler/default.nix) | 341 | 155 | 0 / 1 | off | Keep the explicit development and recovery toolsets. Trace large dependencies to their consumers before changing the NAS and cluster recovery environment. |
| [Orion](../../modules/hosts/orion/default.nix) | 317 | 121 | auto / 0 | on | Preserve the cache builder's separate 2 jobs × 6 cores and memory limits. Compare cache completion time and inference latency under load before tuning either. |
| [Pathfinder](../../modules/hosts/pathfinder/default.nix) | 497 | 123 | auto / 0 | on | Trial one local build with `--max-jobs 2 --cores 2` against defaults on equivalent uncached inputs. Compare wall time, memory pressure and UI responsiveness for oversubscription. |
| [Telstar](../../modules/hosts/telstar/default.nix) | 232 | 76 | auto / 0 | off | Use this ARM OCI configuration to catch architecture assumptions. Verify boot and tailnet SSH in a disposable guest before depending on it. |
| [Vanguard](../../modules/hosts/vanguard/default.nix) | 253 | 82 | auto / 0 | off | The 1 GB resilience node needs DNS and the watchdog. Remove unused cloud tools only after testing both roles and preserving disk-backed temporary space. |
| [Voyager](../../modules/hosts/voyager/default.nix) | 256 | 81 | auto / 0 | off | Split x86 cloud tooling from the backup role. Test a disposable restore and verify receiver startup within the existing 1 GB limit. |
| [Home Assistant](../../modules/hosts/discovery/haos.nix) | — | — | — | — | HAOS runs under Discovery. Check guest startup and USB device reattachment after host changes. The appliance has no independent NixOS output. |

The other outputs, `archinaut-base`, `kepler-cp1-recovery` and `orion-esp-installer`, are image or recovery targets. Check those paths separately when changing shared modules.

## Reproduction and limits

Run from the repository root at the baseline revision, one host at a time. This samples selected attributes without forcing full system derivations.

```bash
for h in $(jq -r '.hosts | to_entries[] | select(.value.role != "appliance") | .key' fleet.json); do
  echo "$h"
  (ulimit -v 5800000
   timeout 18 nix eval --offline --no-write-lock-file \
     --option allow-import-from-derivation false --json \
     ".#nixosConfigurations.$h.config" --apply '
       c: { platform = c.nixpkgs.hostPlatform.system; packages = builtins.length c.environment.systemPackages; services = builtins.length (builtins.attrNames c.systemd.services); jobs = c.nix.settings.max-jobs or null; cores = c.nix.settings.cores or null; upgrade = c.system.autoUpgrade.enable; }') || exit 1
done
```

The local store contained historical system closures for only two hosts. `nix path-info --offline -S` returned 17,265,261,152 bytes for Apollo (`6sw7b8vr…`) and 26,449,973,936 bytes for Kepler (`dnpb019l…`), both version `27.05.20261209.a349d4b`. Their configuration revisions were unverified. These figures cannot establish current size or savings.

For each pilot compare matching built systems with `nix path-info -Sh OLD NEW` and `nix store diff-closures OLD NEW`. Use `nix why-depends` for tools still pulled in transitively. Measure actual update transfer separately. Reject any cut that breaks administration, recovery or role checks. No builds, switches, remote probes or runtime measurements were performed.

## Dendritic module experiment

All 12 host definitions imported both the upstream Sops module and the base profile. The candidate moves the upstream import into the existing NixOS Sops feature in `modules/services/sops.nix`, reached from base. It leaves Home Manager and unrelated host imports alone. Each host retained its ordered system package names, Sops key path, Docker enablement, Nix daemon trust list and wheel password policy. The only difference in the sampled groups was removal of the common Docker entry.

Keep the custom deferred module declaration for now. With the pinned flake-parts module registry, a minimal `flake.modules.home.example` evaluated against Home Manager's `homeManager` class failed with a class mismatch. The otherwise identical `flake.modules.homeManager.example` succeeded. This follows the [upstream class rules](https://flake.parts/options/flake-parts-modules.html). A migration needs coordinated renames of registrations, consumers and structural checks. It would introduce broad churn for a small reduction in local wiring.

## Offline dry runs

All 14 outputs passed the following check with remote builders disabled. The initial 55-second limit interrupted Kepler and Endeavour. The runner also restarted during verification. Longer bounded retries passed. No derivations were built or activated.

```bash
nix build --dry-run --offline --no-link --no-write-lock-file --option builders "" ".#nixosConfigurations.$h.config.system.build.toplevel"
```

The counts below describe derivations missing from Kepler’s local store at evaluation time. They depend on cache history and overlap between systems. Do not rank host footprint by these counts. A fresh store or network substitution would give different results.

| Output | Derivations in offline plan |
| --- | ---: |
| apollo | 16 |
| archinaut | 6,603 |
| archinaut-base | 6,294 |
| challenger | 10,276 |
| discovery | 2,410 |
| endeavour | 10,355 |
| kepler | 28 |
| kepler-cp1-recovery | 8,935 |
| orion | 7,358 |
| orion-esp-installer | 7,358 |
| pathfinder | 10,210 |
| telstar | 6,226 |
| vanguard | 829 |
| voyager | 832 |

Desktop evaluations warned about Stylix version mismatches with NixOS and Home Manager, renamed Rofi settings, deprecated PipeWire JACK enablement and replaced nvtop package aliases. Align Stylix with the pinned releases, migrate the Rofi options to `programs.rofi.settings`, test JACK applications through `pw-jack` and compare GPU support with `nvtop` before dropping the old options.

## Desktop compatibility follow-up

The warnings above describe the first dry runs. The revised input pins [the 27.05 update](https://github.com/nix-community/stylix/commit/8e0f79f88cd6d22f116f5db14eae82e67725872d) from [Stylix PR 2570](https://github.com/nix-community/stylix/pull/2570). The default branch still declared 26.11. At the PR head, Cavalier was both declared and removed, which prevented Home Manager evaluation. The earlier commit avoids that conflict and leaves the version checks on. When the default branch supports 27.05, remove the revision suffix and retest the normal input with `nix flake update stylix` and the desktop assertions below.

```bash
nix eval --json .#nixosConfigurations --apply "$(cat tests/noctalia-desktops/check.nix)"
```

The desktop assertions passed for Challenger, Endeavour and Pathfinder. All three retain Ghostty in Rofi. They and Orion include the PipeWire JACK output without adding its library directory to the global environment. Where a client requires JACK emulation, launch it with `pw-jack <program>`. A local child process loaded PipeWire's libjack through this wrapper. Audio routing, GUI behavior and GPU access still require a live session.

The three desktops, Apollo, Discovery and Kepler each evaluate to one nvtop entry. Pathfinder previously had four and the other desktops had two each. This removes duplicate package declarations. It does not establish a closure size reduction.

All 14 toplevel dry runs passed without evaluation warnings after the compatibility fixes. The fleet sweep also found Archinaut's renamed journal option. Its new `services.journald.settings.Journal.Storage` value evaluated to `persistent` and its repeat dry run passed.

## Package extraction and evaluation follow-up

The package counts above are the original baseline. The final configuration evaluates to the following counts. These include unrelated services' packages and duplicates, so use them to locate changes rather than estimate disk space.

| Host | Before | After |
| --- | ---: | ---: |
| Apollo | 265 | 264 |
| Archinaut | 239 | 190 |
| Archinaut rescue | 236 | 187 |
| Challenger | 496 | 495 |
| Discovery | 284 | 283 |
| Endeavour | 502 | 501 |
| Kepler | 341 | 341 |
| Orion | 317 | 316 |
| Pathfinder | 497 | 494 |
| Telstar | 232 | 183 |
| Vanguard | 253 | 189 |
| Voyager | 256 | 192 |

The minimal x86 shared list has 51 unique outputs. The previous list had 114 unique outputs from 115 entries, including two references to the same FUSE output. For both lists, import the package module with the same locked Linux x86 nixpkgs, evaluate each package's outPath, and run `nix path-info --offline --recursive --json --json-format 1` on all output paths together. Sum narSize once per returned store path. All roots were available after fetching cifs-utils from the official binary cache. The union went from 750 paths (4,919,227,896 bytes) to 370 (1,525,587,288 bytes). A full system can still pull in any of those tools. Preserve backups, SSH and printing before considering further cuts.

All twelve local host definitions kept SSH enabled. Only the rescue image omits first boot. The five light configurations omit Minikube and the Kubernetes aliases. Voyager still gets Compose. Run `nix eval --offline --impure --file tests/packages/check.nix` for the package and provisioning checks. See [workstation isolation](fleet-development-isolation.md) before switching a development host.

The combined OpenBao query returned identical settings, rotation policy and package derivation in three alternating comparisons, with median local read times of 2.41 seconds combined and 5.56 seconds separate. The package-backed audit test passed. A separate Voyager toplevel drvPath evaluation took 16.65 seconds with a fresh user cache and a populated store. Subsequent runs took 12.21, 14.61 and 15.61 seconds under concurrent load. No scheduler settings changed. A Pathfinder concurrency experiment still needs a representative build and interactive workload on that machine.

### Locked nixpkgs review

The root pin is `a349d4b3c`. Of 12 distinct nixpkgs revisions in 28 nodes, three are reached only through the two pinned Kepler recovery graphs (`09061f748`, `5c3cda761`, `b758f1622`). Leave those graphs frozen. Keep the GPU kernel and SecretSpec compatibility pins and the tested Rust toolchains for Herdr and Pi. OpenCode also has an explicit compatibility pin. Evaluate the independent Claude Code and sops-nix package sets separately before changing any follows. Lock nodes alone cannot establish evaluation or runtime savings.
