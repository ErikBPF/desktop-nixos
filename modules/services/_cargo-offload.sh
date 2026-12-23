if [[ ${1:-} == offload ]]; then shift; fi
if [[ ! -r $SCCACHE_CONF ]]; then
  echo "Cannot read distributed sccache credentials" >&2
  exit 1
fi

# sccache sends the compiler environment to the worker. Start a separate daemon.
clean=(env -i HOME="$HOME" PATH="$PATH" SCCACHE_CONF="$SCCACHE_CONF"
  SCCACHE_SERVER_UDS="${XDG_RUNTIME_DIR:?}/sccache-offload.sock"
  SCCACHE_WEBDAV_ENDPOINT="$SCCACHE_WEBDAV_ENDPOINT" SCCACHE_WEBDAV_DISABLE_CREATE_DIR=true)
if ! "${clean[@]}" sccache --dist-status | jq -e '.SchedulerStatus[1].num_servers > 0' >/dev/null; then
  echo "No sccache workers available. Use RUSTC_WRAPPER= cargo for local builds." >&2
  exit 1
fi
for key in RUSTC RUSTC_BOOTSTRAP RUSTC_WORKSPACE_WRAPPER RUSTUP_HOME RUSTUP_TOOLCHAIN \
    NIX_CC_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu NIX_BINTOOLS_WRAPPER_TARGET_HOST_x86_64_unknown_linux_gnu \
    NIX_CC NIX_BINTOOLS NIX_ENFORCE_NO_NATIVE NIX_CFLAGS_COMPILE NIX_LDFLAGS \
    NIX_HARDENING_ENABLE NIX_HARDENING_DISABLE SOURCE_DATE_EPOCH CPATH C_INCLUDE_PATH CPLUS_INCLUDE_PATH OBJC_INCLUDE_PATH GCC_EXEC_PREFIX COMPILER_PATH LIBRARY_PATH \
    NIX_CFLAGS_COMPILE_BEFORE NIX_CFLAGS_LINK NIX_CXXSTDLIB_COMPILE NIX_CXXSTDLIB_LINK \
    NIX_LDFLAGS_BEFORE NIX_LDFLAGS_AFTER NIX_LDFLAGS_HARDEN NIX_DYNAMIC_LINKER \
    NIX_IGNORE_LD_THROUGH_GCC NIX_SET_BUILD_ID NIX_DONT_SET_RPATH; do
  if [[ -v $key ]]; then clean+=("$key=${!key}"); fi
done
# cc-rs supports HOST_CC, TARGET_CC and both spellings of CC_<target>.
# Target triples can include hyphens, which are not shell identifiers.
# Keep these local to Cargo. The compiler wrapper selects worker inputs.
native_keys='(CC|CXX|AR|RANLIB|CFLAGS|CXXFLAGS|CPPFLAGS|ARFLAGS|RANLIBFLAGS|CXXSTDLIB_STATIC|CXXSTDLIB)'
declare -A targets=()
targets_loaded=false
while IFS= read -r -d '' entry; do
  key=${entry%%=*}
  if [[ $key =~ ^(CC_SHELL_ESCAPED_FLAGS|CC_FORCE_DISABLE|CC_KNOWN_WRAPPER_CUSTOM|CRATE_CC_NO_DEFAULTS|CROSS_COMPILE)$ ||
        $key =~ ^(HOST_|TARGET_)?${native_keys}$ ]]; then
    clean+=("$entry")
  elif [[ $key =~ ^${native_keys}_([a-zA-Z0-9_.-]+)$ ]]; then
    suffix=${BASH_REMATCH[2]}
    if ! "$targets_loaded"; then
      if ! target_list=$("${clean[@]}" "${RUSTC:-rustc}" --print target-list </dev/null); then
        echo "Cannot validate native overrides with rustc --print target-list. Set RUSTC or use regular Cargo." >&2
        exit 1
      fi
      while IFS= read -r target; do
        [[ $target =~ ^[a-zA-Z0-9_.-]+$ ]] || continue
        targets[$target]=1
        targets[${target//[-.]/_}]=1
      done <<<"$target_list"
      if (( ${#targets[@]} == 0 )); then
        echo "rustc --print target-list returned no targets" >&2
        exit 1
      fi
      targets_loaded=true
    fi
    [[ -n ${targets[$suffix]:-} ]] || continue
    clean+=("$entry")
  fi
done < <(env -0)
exec "${clean[@]}" RUSTC_WRAPPER="$OFFLOAD_WRAPPER" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" CARGO_INCREMENTAL=0 CARGO_BUILD_JOBS=4 cargo "$@"
