# shellcheck shell=bash
# Checks on the repository checkout itself, shared by setup-dev.sh and
# kind-cluster.sh. Written for bash 3.2 (macOS) too.

# True when PATH_ is on a Windows drive mounted into WSL (/mnt/c/...).
on_windows_drive() {
  case "$1" in
    /mnt/[a-zA-Z] | /mnt/[a-zA-Z]/*) return 0 ;;
  esac
  return 1
}

windows_drive_message() {
  echo "the repository is on the Windows drive ($1). On WSL that breaks things: 'chmod 600' has no effect there, so the generated keys and secrets would be readable from Windows, and Docker mounts from there are slow and unreliable (the cluster can fail to start). Fix, once: run 'scripts/move-to-wsl.sh' to copy the repository to ~/athena inside WSL, then 'cd ~/athena && make setup && make up'."
}

# Number of commits on GitHub that this checkout doesn't have yet, or nothing
# when it can't tell (offline, no upstream, not a git checkout). Never fails.
checkout_behind_count() {
  local repo="$1" upstream fetch
  command -v git >/dev/null 2>&1 || return 0
  upstream="$(git -C "$repo" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null)" || return 0
  fetch=(git -C "$repo" -c credential.interactive=never fetch --quiet "${upstream%%/*}" "${upstream#*/}")
  if command -v timeout >/dev/null 2>&1; then
    GIT_TERMINAL_PROMPT=0 timeout 20 "${fetch[@]}" >/dev/null 2>&1 || return 0
  else
    GIT_TERMINAL_PROMPT=0 "${fetch[@]}" >/dev/null 2>&1 || return 0
  fi
  git -C "$repo" rev-list --count "HEAD..$upstream" 2>/dev/null || true
}

checkout_behind_message() {
  echo "this checkout is $1 commit(s) behind GitHub, so it may be missing fixes. Run 'git pull' first."
}
