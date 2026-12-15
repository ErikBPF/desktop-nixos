# Shared by direnv and the workstation gh and devenv entry points.
project_github() {
  if [[ ${GH_USE_EXPLICIT_TOKEN:-} == 1 && -n ${GH_TOKEN:-} ]]; then
    return 0
  fi
  local dir="${1:-}" field
  if [[ -z "$dir" ]]; then
    # direnv exec keeps the caller's cwd. Ordinary interactive cd follows pwd.
    if [[ ${DIRENV_IN_ENVRC:-} == 1 && ${DIRENV_FILE:-} == /* ]]; then
      dir=${DIRENV_FILE%/*}
    else
      dir=$(pwd -P)
    fi
  fi
  # Compare directory identities so Kepler's /fast aliases work too.
  while [[ -n "$dir" ]]; do
    if [[ "$dir" -ef "$HOME/Documents/nstech" || "$dir" -ef "$HOME/Projects/nstech" ]]; then
      field=work
      break
    elif [[ "$dir" -ef "$HOME/Documents/erik" || "$dir" -ef "$HOME/Projects/erik" ]]; then
      field=personal
      break
    fi
    dir=${dir%/*}
  done
  [[ -n ${field:-} ]] || return 0
  unset GH_TOKEN GITHUB_TOKEN
  export GH_HOST=github.com GH_CONFIG_DIR="$HOME/.config/gh-$field"
}

# direnv exec can load another directory's .envrc while still in the caller's cwd.
if [[ ${DIRENV_IN_ENVRC:-} && ${1:-} == source_env && ${2:-} == /* ]]; then
  project_github "${2%/*}"
fi
