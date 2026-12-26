#!/usr/bin/env bats

setup() {
  cd "$BATS_TEST_DIRNAME/../.."
  nix eval --raw --impure --expr '
    let cache = (import ./modules/services/nix-cache.nix { self = ./.; }).flake.modules.nixos.nix-cache;
    in (cache { config = {}; pkgs = {}; lib = {}; }).systemd.services.nix-cache-builder.script
  ' > "$BATS_TEST_TMPDIR/warm"
  cd "$BATS_TEST_TMPDIR"
  export STATE_DIRECTORY="$PWD" NIX_REMOTE="$PWD/store"
  mkdir -p repo/.git bin
  printf '#!/usr/bin/env bash\nexit 0\n' > bin/git
  # Keep the real build flags and local store. Replace only the fleet installable.
  cat > bin/nix <<'SH'
#!/usr/bin/env bash
set -eu
case "${!#}" in
  .#nixosConfigurations.discovery.config.system.build.toplevel)
    exec "$REAL_NIX" "${@:1:$#-1}" --offline "$TARGET" ;;
  *) [[ " $* " == *" --no-link "* ]] || exit 1 ;;
esac
SH
  chmod +x bin/*
  REAL_NIX=$(command -v nix)
  export REAL_NIX PATH="$PWD/bin:$PATH"
}

@test "Discovery retains the last successful closure across failed warms" {
  echo first > system
  TARGET=$("$REAL_NIX" store add-file system)
  export TARGET
  run bash warm
  [ "$status" -eq 0 ]
  [ "$(readlink discovery)" = "$TARGET" ]
  nix-store --query --roots "$TARGET" | grep -Fx "$PWD/discovery -> $TARGET"

  first=$TARGET
  TARGET=./missing
  run bash warm
  [ "$status" -ne 0 ]
  [[ "$output" == *":: voyager ok"* ]]
  [[ "$output" == *"Cache builder failed for: discovery"* ]]
  [ "$(readlink discovery)" = "$first" ]
  nix-store --query --roots "$first" | grep -Fx "$PWD/discovery -> $first"

  echo second > system
  TARGET=$("$REAL_NIX" store add-file system)
  run bash warm
  [ "$status" -eq 0 ]
  [ "$TARGET" != "$first" ]
  [ "$(readlink discovery)" = "$TARGET" ]
  nix-store --query --roots "$TARGET" | grep -Fx "$PWD/discovery -> $TARGET"
  nix-store --gc --print-dead > collectible
  grep -Fx "$first" collectible
  ! grep -Fx "$TARGET" collectible
}
