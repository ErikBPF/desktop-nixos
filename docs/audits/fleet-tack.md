# Keep flakes for fleet inputs

The development shell reached the same derivation with both resolvers. The measured difference changed direction between workloads. There is no evidence here that replacing the fleet lock would improve performance.

## Isolated pilot

On Kepler, Nix 2.35.6 and [Tack](https://github.com/manic-systems/tack) 2.0.0 used the pins from `40fafccb`. Tests ran in temporary directories outside this checkout. Each pair alternated execution order. The table gives median wall time and peak resident memory per Nix process after dropping the first pair. The store was populated, each invocation started a new process and Nix evaluation caching was disabled. Other local checks were running, so timings are directional.

| Workload | Pairs retained | Flake | Tack |
| --- | ---: | ---: | ---: |
| Read import-tree's flake.nix | 21 | 50.3 ms, 54,908 KiB | 48.6 ms, 57,656 KiB |
| Evaluate desktop dev shell drvPath | 11 | 2,494 ms, 329,916 KiB | 2,657 ms, 337,580 KiB |

Both paths returned identical bytes for import-tree at `eb1b52eaecc57f7c136d07ae8a93e724dfecac46`. Running `tack freeze tree` then `tack undo` restored both pin files byte for byte. Both shell evaluations returned `y65pxdfn6xsnb57jh7ndlsr00r78df8f-nix-shell.drv`. No shell was entered. The comparison excludes the pre-commit hook, network fetch costs, cold stores, CI integration, full fleet evaluation, deployment and runtime performance.

## Repeat the shell comparison

Copy [the shell module](../../modules/dev-shell.nix) as `shell.nix` into two empty directories. Use the following `drv.nix` in both.

```nix
src: let
  pkgs = import src { system = "x86_64-linux"; };
in ((import ./shell.nix).perSystem {
  inherit pkgs;
  config.pre-commit.installationScript = "";
}).devShells.default.drvPath
```

Use this `flake.nix` in one directory and run `nix flake lock`.

```nix
{
  inputs.pkgs.url = "github:nixos/nixpkgs?rev=a349d4b3ce421fa2a68b233bf13609665ebf0884";
  inputs.pkgs.flake = false;
  outputs = {self, pkgs}: {result = import ./drv.nix pkgs;};
}
```

In the second directory run the following.

```bash
tack init
tack add pkgs 'github:nixos/nixpkgs?rev=a349d4b3ce421fa2a68b233bf13609665ebf0884' --fetch
echo 'import ./drv.nix (import ./.tack).pkgs' >default.nix
```

Tack's fetch-only pin returns a path string directly. The initial attempt to use `.outPath` failed. Compare `nix eval --offline --option eval-cache false --raw .#result` with `nix eval --offline --option eval-cache false --raw -f default.nix`. Check output equality on every pair. Use elapsed monotonic time and child peak RSS from wait4.

## Decision

Keep one authoritative flake lock. The 28 nixpkgs nodes span 12 revisions. Audit one input at a time and preserve intentional toolchain pins. Revisit Tack only for a concrete need such as signer policy or source-only projects. A fleet migration would also have to preserve update-safe rollback, CI, deployment and consumer interfaces.
