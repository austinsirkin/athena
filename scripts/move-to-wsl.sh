#!/usr/bin/env bash
# Copy this repository from the Windows drive into WSL's own disk, on the same
# branch, and point it at the same GitHub remote.
#
#   scripts/move-to-wsl.sh [destination]     (default: ~/athena)
#
# It clones from the local copy, so no GitHub sign-in is needed, then tries
# 'git pull' to pick up anything newer. Generated secrets are NOT copied: the
# new copy makes its own, private ones. Nothing in the old copy is changed.
set -Eeuo pipefail

die() {
  echo "move-to-wsl: $*" >&2
  exit 1
}

main() {
  local src dest url branch
  src="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  dest="${1:-$HOME/athena}"
  case "$dest" in
    /*) ;;
    *) dest="$(pwd)/$dest" ;;
  esac
  case "$dest" in
    /mnt/[a-zA-Z] | /mnt/[a-zA-Z]/*) die "$dest is on the Windows drive too; pick a folder inside WSL, such as ~/athena" ;;
  esac
  [[ -e "$dest" ]] && die "$dest already exists. If it is a copy of this repository: cd $dest && git pull && make setup && make up. Otherwise pass another folder: scripts/move-to-wsl.sh ~/code/athena"
  command -v git >/dev/null 2>&1 || die "git is not installed (sudo apt-get install git)"

  # Windows-created checkouts belong to another user as far as WSL's git is
  # concerned; trust this one path for these commands only.
  url="$(git -c safe.directory="$src" -C "$src" remote get-url origin 2>/dev/null || true)"
  branch="$(git -c safe.directory="$src" -C "$src" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
  [[ -n "$branch" && "$branch" != "HEAD" ]] || die "could not tell which branch $src is on"

  echo "Copying $src ($branch) to $dest ..."
  mkdir -p "$(dirname "$dest")"
  git -c safe.directory="$src" -c safe.directory="$src/.git" clone --quiet --branch "$branch" "$src" "$dest" ||
    die "git clone failed (see above)"
  if [[ -n "$url" ]]; then
    git -C "$dest" remote set-url origin "$url"
    if GIT_TERMINAL_PROMPT=0 git -C "$dest" pull --quiet --ff-only origin "$branch" 2>/dev/null; then
      echo "Updated from $url."
    else
      echo "Could not update from GitHub without signing in; run 'git pull' in $dest to get the latest changes."
    fi
  fi
  echo
  echo "Done. Continue in the new copy:"
  echo "  cd $dest && make setup && make up"
  echo "Keys generated in the old copy were not copied. Delete them there when convenient:"
  echo "  rm -rf '$src/infra/k8s/overlays/local/.secrets' '$src/infra/kind/.secrets'"
}

main "$@"
