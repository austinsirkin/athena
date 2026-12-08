#!/usr/bin/env bash
# Install everything needed to build, run and test Athena on this machine.
#
#   scripts/setup-dev.sh [--yes] [--dry-run] [--prefix DIR] [--skip-docker]
#                        [--install-docker-engine] [--no-modify-path]
#                        [--skip-project-deps] [--force]
#
# Supported: Ubuntu and Debian (including under WSL2 on Windows) and macOS,
# on amd64 and arm64. Safe to run again: anything already installed at a
# suitable version is left alone.
#
# Every download is pinned to a version and checked against a SHA-256 taken
# from the publisher's release files; a mismatch stops that install and leaves
# nothing behind. Command-line tools go into PREFIX/bin (default ~/.local/bin),
# so nothing outside your home folder changes except the system packages
# (apt or Homebrew), which are only installed with your confirmation or --yes.
#
# Written for bash 3.2 as well, because that is the bash macOS ships.

# --- Pinned versions and checksums ---------------------------------------------
# To upgrade a tool, change its version here and replace all four checksums with
# the values from the publisher's checksum file for that release.
KIND_VERSION="0.33.0"
KUBECTL_VERSION="1.37.3"
UV_VERSION="0.13.13"
NODE_VERSION="24.23.0"
AGE_VERSION="1.4.0"
PYTHON_VERSION="3.14"

# Oldest versions this project works with. A tool already on PATH at this
# version or newer is used as it is (unless --force).
KIND_MIN="0.24.0"
KUBECTL_MIN="1.33.0"
UV_MIN="0.8.0"
NODE_MIN="24.0.0"
AGE_MIN="1.1.0"
DOCKER_MIN="23.0.0"

# Docker's apt repository signing key (https://docs.docker.com/engine/install/).
DOCKER_GPG_FINGERPRINT="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"

TOOLS="kind kubectl uv node age"
APT_PACKAGES="make curl git openssl ca-certificates tar xz-utils"
BREW_PACKAGES="bash make openssl@3"
PATH_MARKER_BEGIN="# >>> athena dev tools >>>"
PATH_MARKER_END="# <<< athena dev tools <<<"

# Overridable so the tests can describe other machines.
OS_RELEASE_FILE="${ATHENA_OS_RELEASE_FILE:-/etc/os-release}"
PROC_VERSION_FILE="${ATHENA_PROC_VERSION_FILE:-/proc/version}"
# Exists only when systemd is the init system (PID 1).
SYSTEMD_RUN_DIR="${ATHENA_SYSTEMD_RUN_DIR:-/run/systemd/system}"

# shellcheck source=lib/checkout.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/checkout.sh"
# shellcheck source=lib/docker-hints.sh
. "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/docker-hints.sh"

# --- Options and state -----------------------------------------------------------
PREFIX="${HOME}/.local"
ASSUME_YES=0
DRY_RUN=0
SKIP_DOCKER=0
INSTALL_DOCKER=0
MODIFY_PATH=1
SKIP_PROJECT=0
FORCE=0
ALLOW_WINDOWS_DRIVE=0
CHECK_UPDATES=1
REPO_ROOT=""
WORK_DIR=""

OS=""            # linux | darwin
ARCH=""          # amd64 | arm64
WSL=0            # 0 = not WSL, 2 = WSL2 (WSL1 is refused)
DISTRO=""        # os-release ID, or macos
DISTRO_FAMILY="" # debian | other | macos
DOCKER_REPO_OS=""
DOCKER_CODENAME=""

RESULT_NAMES=()
RESULT_STATUS=()
RESULT_DETAIL=()

# --- Output ----------------------------------------------------------------------
info() { printf '%s\n' "==> $*"; }
warn() { printf '%s\n' "setup-dev: WARNING: $*" >&2; }
err() { printf '%s\n' "setup-dev: ERROR: $*" >&2; }
die() {
  err "$*"
  exit 1
}

# record NAME STATUS DETAIL, where STATUS is ok | installed | would-install |
# skipped | warning | failed. Only "failed" makes the script exit non-zero.
record() {
  RESULT_NAMES+=("$1")
  RESULT_STATUS+=("$2")
  RESULT_DETAIL+=("${3:-}")
  case "$2" in
    failed) err "$1: ${3:-failed}" ;;
    warning) warn "$1: ${3:-}" ;;
    *) info "$1: $2${3:+ ($3)}" ;;
  esac
}

failure_count() {
  local n=0 s
  for s in ${RESULT_STATUS[@]+"${RESULT_STATUS[@]}"}; do
    [[ "$s" == "failed" ]] && n=$((n + 1))
  done
  echo "$n"
}

print_summary() {
  local i
  printf '\n%-20s %-14s %s\n' "COMPONENT" "STATUS" "DETAIL"
  for ((i = 0; i < ${#RESULT_NAMES[@]}; i++)); do
    printf '%-20s %-14s %s\n' "${RESULT_NAMES[i]}" "${RESULT_STATUS[i]}" "${RESULT_DETAIL[i]}"
  done
}

usage() {
  cat <<'EOF'
Usage: scripts/setup-dev.sh [options]

Installs the tools Athena needs: make, git, curl, openssl, Docker (checked),
kind, kubectl, uv with Python 3.14, Node.js 24 and age, then the project's
Python and npm dependencies.

Options:
  -y, --yes                 Don't ask before installing system packages
  -n, --dry-run             Show what would be installed and change nothing
      --prefix DIR          Where to install the tools (default: ~/.local)
      --skip-docker         Don't check for Docker
      --install-docker-engine
                            On Ubuntu/Debian (and WSL2), install Docker Engine
                            from Docker's apt repository if Docker is missing
      --no-modify-path      Don't add PREFIX/bin to your shell start-up file
      --skip-project-deps   Don't install Python 3.14 or the project's
                            Python and npm dependencies
      --force               Install the pinned versions even if a suitable
                            version is already on PATH
      --allow-windows-drive On WSL, run even though the repository is under
                            /mnt/<drive> (not recommended)
      --no-update-check     Don't check GitHub for newer commits
  -h, --help                Show this help

Exit status: 0 when everything is ready, 1 when something could not be
installed (see the summary), 2 for a usage error.
EOF
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -y | --yes) ASSUME_YES=1 ;;
      -n | --dry-run) DRY_RUN=1 ;;
      --prefix)
        [[ $# -ge 2 && -n "$2" ]] || {
          err "--prefix needs a directory"
          return 2
        }
        PREFIX="$2"
        shift
        ;;
      --prefix=*) PREFIX="${1#--prefix=}" ;;
      --skip-docker) SKIP_DOCKER=1 ;;
      --install-docker-engine) INSTALL_DOCKER=1 ;;
      --no-modify-path) MODIFY_PATH=0 ;;
      --skip-project-deps) SKIP_PROJECT=1 ;;
      --force) FORCE=1 ;;
      --allow-windows-drive) ALLOW_WINDOWS_DRIVE=1 ;;
      --no-update-check) CHECK_UPDATES=0 ;;
      -h | --help)
        usage
        exit 0
        ;;
      *)
        err "unknown option: $1 (see --help)"
        return 2
        ;;
    esac
    shift
  done
  [[ -n "$PREFIX" ]] || {
    err "--prefix must not be empty"
    return 2
  }
  case "$PREFIX" in
    /*) ;;
    *) PREFIX="$(pwd)/$PREFIX" ;;
  esac
}

# --- Helpers ---------------------------------------------------------------------
current_uid() { id -u; }
have() { command -v "$1" >/dev/null 2>&1; }

# Run a command as root: directly when already root, otherwise through sudo.
as_root() {
  if [[ "$(current_uid)" -eq 0 ]]; then
    "$@"
  elif have sudo; then
    sudo "$@"
  else
    err "root is needed to run: $* (install sudo, or run this script as root)"
    return 1
  fi
}

# Ask before a system-wide change. --yes answers yes; without a terminal to
# ask on, the answer is no and the message says how to proceed.
confirm() {
  local answer=""
  [[ "$ASSUME_YES" -eq 1 ]] && return 0
  if [[ -t 0 ]]; then
    read -r -p "$1 [y/N] " answer || return 1
    [[ "$answer" == [yY]* ]]
  else
    warn "$1 Not confirmed: re-run with --yes to allow it."
    return 1
  fi
}

# True when version $1 >= version $2 (numeric, dot-separated, up to 3 parts).
version_ge() {
  local a="${1#v}" b="${2#v}" i x y
  local -a av bv
  IFS=. read -r -a av <<<"$a"
  IFS=. read -r -a bv <<<"$b"
  for i in 0 1 2; do
    x="${av[i]:-0}"
    y="${bv[i]:-0}"
    x="${x%%[!0-9]*}"
    y="${y%%[!0-9]*}"
    x=$((10#${x:-0}))
    y=$((10#${y:-0}))
    if ((x > y)); then return 0; fi
    if ((x < y)); then return 1; fi
  done
  return 0
}

# First x.y.z found in the input.
extract_version() {
  grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -n 1
}

sha256_of() {
  if have sha256sum; then
    sha256sum "$1" | awk '{print $1}'
  elif have shasum; then
    shasum -a 256 "$1" | awk '{print $1}'
  elif have openssl; then
    openssl dgst -sha256 -r "$1" | awk '{print $1}'
  else
    err "no SHA-256 tool found (need sha256sum, shasum or openssl)"
    return 1
  fi
}

# download_verified URL DEST SHA256: DEST only appears if the checksum matches.
download_verified() {
  local url="$1" dest="$2" expected="$3" actual
  if [[ ! "$expected" =~ ^[0-9a-f]{64}$ ]]; then
    err "no valid pinned checksum for $url"
    return 1
  fi
  if ! have curl; then
    err "curl is not installed (it comes with the system packages step)"
    return 1
  fi
  rm -f "$dest.part"
  if ! curl -fsSL --proto '=https' --tlsv1.2 --retry 3 --retry-delay 2 \
    --connect-timeout 20 -o "$dest.part" "$url"; then
    rm -f "$dest.part"
    err "download failed: $url (check your network or proxy)"
    return 1
  fi
  actual="$(sha256_of "$dest.part")" || {
    rm -f "$dest.part"
    return 1
  }
  if [[ "$actual" != "$expected" ]]; then
    rm -f "$dest.part"
    err "checksum mismatch for $url: expected $expected, got $actual. Nothing was installed."
    return 1
  fi
  mv -f "$dest.part" "$dest"
}

# --- Platform detection ----------------------------------------------------------
# Value of KEY in an os-release file, without quotes. Parsed, never sourced.
os_release_value() {
  local key="$1" line value
  [[ -r "$OS_RELEASE_FILE" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    case "$line" in
      "$key"=*)
        value="${line#*=}"
        value="${value#\"}"
        value="${value%\"}"
        value="${value#\'}"
        value="${value%\'}"
        printf '%s\n' "$value"
        return 0
        ;;
    esac
  done <"$OS_RELEASE_FILE"
}

detect_platform() {
  local kernel machine id id_like
  kernel="$(uname -s)"
  machine="$(uname -m)"
  case "$kernel" in
    Linux) OS=linux ;;
    Darwin) OS=darwin ;;
    MINGW* | MSYS* | CYGWIN*)
      err "native Windows shells are not supported. Install WSL2 with Ubuntu (in PowerShell: wsl --install -d Ubuntu), open Ubuntu and run this script there."
      return 1
      ;;
    *)
      err "unsupported operating system: $kernel (supported: Linux, macOS, Windows through WSL2)"
      return 1
      ;;
  esac
  case "$machine" in
    x86_64 | amd64) ARCH=amd64 ;;
    aarch64 | arm64) ARCH=arm64 ;;
    *)
      err "unsupported CPU architecture: $machine (supported: x86_64, arm64)"
      return 1
      ;;
  esac

  WSL=0
  if [[ "$OS" == "darwin" ]]; then
    DISTRO=macos
    DISTRO_FAMILY=macos
    return 0
  fi

  if [[ -r "$PROC_VERSION_FILE" ]] && grep -qi microsoft "$PROC_VERSION_FILE"; then
    if grep -qiE 'wsl2|microsoft-standard' "$PROC_VERSION_FILE"; then
      WSL=2
    else
      err "this is WSL1. Docker and kind need WSL2: in PowerShell run 'wsl --set-version <distro> 2', then run this script again."
      return 1
    fi
  fi

  id="$(os_release_value ID)"
  id_like="$(os_release_value ID_LIKE)"
  DISTRO="${id:-unknown}"
  case " $id $id_like " in
    *" ubuntu "* | *" debian "*) DISTRO_FAMILY=debian ;;
    *) DISTRO_FAMILY=other ;;
  esac
  case " $id $id_like " in
    *" ubuntu "*)
      DOCKER_REPO_OS=ubuntu
      DOCKER_CODENAME="$(os_release_value UBUNTU_CODENAME)"
      [[ -n "$DOCKER_CODENAME" ]] || DOCKER_CODENAME="$(os_release_value VERSION_CODENAME)"
      ;;
    *" debian "*)
      DOCKER_REPO_OS=debian
      DOCKER_CODENAME="$(os_release_value VERSION_CODENAME)"
      ;;
  esac
}

describe_platform() {
  local what="$DISTRO"
  [[ "$WSL" -eq 2 ]] && what="$what (WSL2)"
  echo "$what $OS/$ARCH"
}

# --- Tool catalogue --------------------------------------------------------------
pinned_version() {
  case "$1" in
    kind) echo "$KIND_VERSION" ;;
    kubectl) echo "$KUBECTL_VERSION" ;;
    uv) echo "$UV_VERSION" ;;
    node) echo "$NODE_VERSION" ;;
    age) echo "$AGE_VERSION" ;;
    *) return 1 ;;
  esac
}

min_version() {
  case "$1" in
    kind) echo "$KIND_MIN" ;;
    kubectl) echo "$KUBECTL_MIN" ;;
    uv) echo "$UV_MIN" ;;
    node) echo "$NODE_MIN" ;;
    age) echo "$AGE_MIN" ;;
    *) return 1 ;;
  esac
}

# tool_checksum TOOL OS ARCH: SHA-256 of the release file for that platform.
tool_checksum() {
  case "$1:$2:$3" in
    kind:linux:amd64) echo aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d ;;
    kind:linux:arm64) echo 20022bee6cfcd5086cb7234d218e3454e6090022f2a8f55d1fa7fcf42c3867a2 ;;
    kind:darwin:amd64) echo 5a99f26f57246dc9319dd294803313197a0f34d33c525b3ea8b655db5916ece0 ;;
    kind:darwin:arm64) echo 0c8c7dbe5e23594a198b786c4bc13dacc101fa6196b0cb0b23a1ca44e61f4b4f ;;
    kubectl:linux:amd64) echo 9a1b55af2795b25dd288dbef62387db9b5530087ab918d28c6ad067f2e3cb07c ;;
    kubectl:linux:arm64) echo da160b41491cc5c5e575d78bb665810fb900f70fad666d834094b24ec56d304f ;;
    kubectl:darwin:amd64) echo 82db1bc2b466e9f46ed36d609d8c10523a425664e6e648a666df252b9502fe9e ;;
    kubectl:darwin:arm64) echo 7ac1234e7731e902e5ab2153e2ed29bbe7abddd7b0be5ffd94afb7df47da8f27 ;;
    uv:linux:amd64) echo f5721ccf97321af0b405ca7d615a830a332848e3dfb293bcd93e95c829ab37a9 ;;
    uv:linux:arm64) echo 0fde2c32458c8679c6abfd391a99a3c313527d777859ac2331aa9882bff0aa9e ;;
    uv:darwin:amd64) echo 3d03adbdd9f943190a6cc21042396d084f5389a2f2fdeea947616ed8f39d90f5 ;;
    uv:darwin:arm64) echo 9e859ab62a9ad9a37ad8f33bb6982fd1529f1d6cd166355b77eb30fec703a5e5 ;;
    node:linux:amd64) echo 2fc22187ff0f84142061112bb34fa8e1f5161172f0735b8aa98ba45917fa2369 ;;
    node:linux:arm64) echo 2887a787e600588c0bac69748f8544b5627aff1e6957634225e6f59940297d7b ;;
    node:darwin:amd64) echo 8013a7c72370838f725c1bd38ca6929b80c55feec57a0503b0eae0ed979558b0 ;;
    node:darwin:arm64) echo 4826b81554389e505b393282725544a0dbf3604701d6a1f3701810632200c017 ;;
    age:linux:amd64) echo 63d2f666efd5456eff86c956449ecb322f2b6eb6c5a5af4714ebb318650867cd ;;
    age:linux:arm64) echo 2d6f8a8c3eb30f365103993601a71fce71e57eeccf6a4c43c42192f899eab436 ;;
    age:darwin:amd64) echo 1e85787809b37cd1917f67029f47f47ee9c9940545beb1f60e08ee5feac3fade ;;
    age:darwin:arm64) echo 4df1e454ac5385da12332df159e74c1c834cd59aac80dc084d0dcac3a9ce4876 ;;
    *) return 1 ;;
  esac
}

# Platform names as each publisher spells them.
uv_triple() {
  local cpu sys
  case "$2" in amd64) cpu=x86_64 ;; arm64) cpu=aarch64 ;; *) return 1 ;; esac
  case "$1" in linux) sys=unknown-linux-gnu ;; darwin) sys=apple-darwin ;; *) return 1 ;; esac
  echo "$cpu-$sys"
}

node_platform() {
  case "$2" in amd64) echo "$1-x64" ;; arm64) echo "$1-arm64" ;; *) return 1 ;; esac
}

tool_url() {
  local tool="$1" os="$2" arch="$3" v
  v="$(pinned_version "$tool")" || return 1
  case "$tool" in
    kind) echo "https://github.com/kubernetes-sigs/kind/releases/download/v$v/kind-$os-$arch" ;;
    kubectl) echo "https://dl.k8s.io/release/v$v/bin/$os/$arch/kubectl" ;;
    uv) echo "https://github.com/astral-sh/uv/releases/download/$v/uv-$(uv_triple "$os" "$arch").tar.gz" ;;
    node) echo "https://nodejs.org/dist/v$v/node-v$v-$(node_platform "$os" "$arch").tar.xz" ;;
    age) echo "https://github.com/FiloSottile/age/releases/download/v$v/age-v$v-$os-$arch.tar.gz" ;;
    *) return 1 ;;
  esac
}

# tool_version_of TOOL COMMAND: version printed by COMMAND, empty if it fails.
tool_version_of() {
  local tool="$1" cmd="$2" out
  case "$tool" in
    kind) out="$("$cmd" version 2>/dev/null)" ;;
    kubectl) out="$("$cmd" version --client 2>/dev/null)" ;;
    *) out="$("$cmd" --version 2>/dev/null)" ;;
  esac || return 0
  printf '%s\n' "$out" | extract_version || true
}

# Copy a file into PREFIX/bin atomically (temp file + rename in the same folder).
place_binary() {
  local src="$1" name="$2" tmp="$PREFIX/bin/.$2.tmp.$$"
  if ! { cp "$src" "$tmp" && chmod 0755 "$tmp" && mv -f "$tmp" "$PREFIX/bin/$name"; }; then
    rm -f "$tmp"
    err "could not write $PREFIX/bin/$name"
    return 1
  fi
}

install_tool() {
  local tool="$1" url sha archive dir
  url="$(tool_url "$tool" "$OS" "$ARCH")" || {
    err "no download for $tool on $OS/$ARCH"
    return 1
  }
  sha="$(tool_checksum "$tool" "$OS" "$ARCH")" || {
    err "no pinned checksum for $tool on $OS/$ARCH"
    return 1
  }
  archive="$WORK_DIR/$tool.download"
  download_verified "$url" "$archive" "$sha" || return 1
  dir="$WORK_DIR/$tool.extract"
  rm -rf "$dir" && mkdir -p "$dir"
  case "$tool" in
    kind | kubectl) place_binary "$archive" "$tool" ;;
    uv)
      tar -xzf "$archive" -C "$dir" || return 1
      place_binary "$dir/uv-$(uv_triple "$OS" "$ARCH")/uv" uv &&
        place_binary "$dir/uv-$(uv_triple "$OS" "$ARCH")/uvx" uvx
      ;;
    age)
      tar -xzf "$archive" -C "$dir" || return 1
      place_binary "$dir/age/age" age && place_binary "$dir/age/age-keygen" age-keygen
      ;;
    node) install_node "$archive" "$dir" ;;
    *) return 1 ;;
  esac
}

# Node is a folder (binary + bundled npm): unpack it under PREFIX/lib and link
# node, npm and npx into PREFIX/bin.
install_node() {
  local archive="$1" dir="$2" name target b
  name="node-v$NODE_VERSION-$(node_platform "$OS" "$ARCH")"
  target="$PREFIX/lib/$name"
  tar -xJf "$archive" -C "$dir" || {
    err "could not unpack Node.js (is xz installed?)"
    return 1
  }
  mkdir -p "$PREFIX/lib" || return 1
  rm -rf "$target" && mv "$dir/$name" "$target" || return 1
  for b in node npm npx; do
    ln -sfn "$target/bin/$b" "$PREFIX/bin/$b" || return 1
  done
}

# ensure_tool TOOL: keep a suitable installed version, otherwise install the
# pinned one into PREFIX/bin and check it runs.
ensure_tool() {
  local tool="$1" pinned min found="" found_at="" local_v
  pinned="$(pinned_version "$tool")"
  min="$(min_version "$tool")"

  local_v="$(tool_version_of "$tool" "$PREFIX/bin/$tool" 2>/dev/null)"
  if [[ -x "$PREFIX/bin/$tool" && "$local_v" == "$pinned" ]]; then
    record "$tool" ok "$pinned in $PREFIX/bin"
    return 0
  fi

  if [[ "$FORCE" -eq 0 ]] && found_at="$(command -v "$tool" 2>/dev/null)"; then
    found="$(tool_version_of "$tool" "$found_at")"
    if [[ -n "$found" ]] && version_ge "$found" "$min"; then
      record "$tool" ok "$found at $found_at"
      return 0
    fi
    warn "$tool ${found:-of unknown version} at $found_at is older than $min; installing $pinned into $PREFIX/bin"
  fi

  if [[ "$DRY_RUN" -eq 1 ]]; then
    record "$tool" would-install "$pinned into $PREFIX/bin"
    return 0
  fi

  info "Installing $tool $pinned"
  if ! install_tool "$tool"; then
    record "$tool" failed "could not install $pinned (see the error above)"
    return 1
  fi
  local_v="$(tool_version_of "$tool" "$PREFIX/bin/$tool")"
  if [[ "$local_v" != "$pinned" ]]; then
    record "$tool" failed "installed, but '$PREFIX/bin/$tool' reports '${local_v:-nothing}' instead of $pinned"
    return 1
  fi
  record "$tool" installed "$pinned into $PREFIX/bin"
}

# --- System packages -------------------------------------------------------------
apt_missing_packages() {
  local pkg missing=""
  for pkg in "$@"; do
    dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" ||
      missing="$missing $pkg"
  done
  echo "${missing# }"
}

apt_install() {
  as_root env DEBIAN_FRONTEND=noninteractive apt-get update -q &&
    as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "$@"
}

brew_path() {
  local b
  for b in "$(command -v brew 2>/dev/null)" /opt/homebrew/bin/brew /usr/local/bin/brew; do
    [[ -n "$b" && -x "$b" ]] && {
      echo "$b"
      return 0
    }
  done
  return 1
}

step_system_packages() {
  local missing cmd
  case "$DISTRO_FAMILY" in
    debian)
      # shellcheck disable=SC2086 # word splitting intended: package list
      missing="$(apt_missing_packages $APT_PACKAGES)"
      if [[ -z "$missing" ]]; then
        record "system packages" ok "$APT_PACKAGES"
        return 0
      fi
      if [[ "$DRY_RUN" -eq 1 ]]; then
        record "system packages" would-install "apt-get install $missing"
        return 0
      fi
      if ! confirm "Install with apt (needs sudo): $missing?"; then
        record "system packages" failed "not installed: $missing. Run: sudo apt-get install $missing"
        return 1
      fi
      # shellcheck disable=SC2086
      if apt_install $missing; then
        record "system packages" installed "$missing"
      else
        record "system packages" failed "apt-get could not install: $missing"
        return 1
      fi
      ;;
    macos)
      local brew pkg
      if ! brew="$(brew_path)"; then
        record "system packages" failed "Homebrew is required on macOS: install it from https://brew.sh, then run this script again"
        return 1
      fi
      missing=""
      for pkg in $BREW_PACKAGES; do
        "$brew" list --versions "$pkg" >/dev/null 2>&1 || missing="$missing $pkg"
      done
      missing="${missing# }"
      if [[ -z "$missing" ]]; then
        record "system packages" ok "$BREW_PACKAGES (Homebrew)"
        return 0
      fi
      if [[ "$DRY_RUN" -eq 1 ]]; then
        record "system packages" would-install "brew install $missing"
        return 0
      fi
      if ! confirm "Install with Homebrew: $missing?"; then
        record "system packages" failed "not installed: $missing. Run: brew install $missing"
        return 1
      fi
      # shellcheck disable=SC2086
      if "$brew" install $missing; then
        record "system packages" installed "$missing (Homebrew)"
      else
        record "system packages" failed "brew could not install: $missing"
        return 1
      fi
      ;;
    *)
      missing=""
      for cmd in make curl git openssl tar xz; do
        have "$cmd" || missing="$missing $cmd"
      done
      missing="${missing# }"
      if [[ -z "$missing" ]]; then
        record "system packages" ok "found make curl git openssl tar xz"
      else
        record "system packages" failed "$DISTRO is not Ubuntu/Debian, so install these with your package manager: $missing"
        return 1
      fi
      ;;
  esac
}

# The Makefile needs GNU make 3.82+ (.SHELLFLAGS); macOS ships 3.81 as make,
# Homebrew's is gmake (and 'make' through the PATH block).
check_make() {
  local m v
  for m in make gmake; do
    have "$m" || continue
    v="$("$m" --version 2>/dev/null | head -n 1)"
    case "$v" in
      "GNU Make"*)
        if version_ge "$(printf '%s\n' "$v" | grep -oE '[0-9]+(\.[0-9]+)+' | head -n 1)" 3.82; then
          record "GNU make" ok "$v ($m)"
          return 0
        fi
        ;;
    esac
  done
  if [[ "$DRY_RUN" -eq 1 ]]; then
    record "GNU make" would-install "with the system packages"
    return 0
  fi
  record "GNU make" failed "GNU make 3.82 or newer was not found (install the system packages first)"
  return 1
}

# --- PATH ------------------------------------------------------------------------
shell_rc_file() {
  case "$(basename "${SHELL:-/bin/bash}")" in
    zsh) echo "${ZDOTDIR:-$HOME}/.zshrc" ;;
    bash)
      if [[ "$OS" == "darwin" ]]; then echo "$HOME/.bash_profile"; else echo "$HOME/.bashrc"; fi
      ;;
    *) echo "$HOME/.profile" ;;
  esac
}

path_block() {
  local brew brew_prefix
  echo "$PATH_MARKER_BEGIN"
  echo "# Added by athena scripts/setup-dev.sh; safe to remove."
  if [[ "$OS" == "darwin" ]] && brew="$(brew_path)"; then
    brew_prefix="$(dirname "$(dirname "$brew")")"
    echo "eval \"\$($brew shellenv)\""
    echo "export PATH=\"$brew_prefix/opt/make/libexec/gnubin:$brew_prefix/opt/openssl@3/bin:\$PATH\""
  fi
  echo "export PATH=\"$PREFIX/bin:\$PATH\""
  echo "$PATH_MARKER_END"
}

# Write the block into the start-up file once; a block from an earlier run with
# different contents is replaced in place, so running again never duplicates it.
ensure_path_block() {
  local rc block current tmp
  rc="$(shell_rc_file)"
  block="$(path_block)"
  if [[ -f "$rc" ]]; then
    current="$(awk -v b="$PATH_MARKER_BEGIN" -v e="$PATH_MARKER_END" \
      '$0==b{p=1} p{print} $0==e{p=0}' "$rc")"
    if [[ "$current" == "$block" ]]; then
      record "PATH" ok "already set in $rc"
      return 0
    fi
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    record "PATH" would-install "add $PREFIX/bin to PATH in $rc"
    return 0
  fi
  tmp="$(mktemp)" || return 1
  if [[ -f "$rc" ]]; then
    awk -v b="$PATH_MARKER_BEGIN" -v e="$PATH_MARKER_END" \
      '$0==b{skip=1; next} $0==e{skip=0; next} !skip{print}' "$rc" >"$tmp"
  fi
  printf '\n%s\n' "$block" >>"$tmp"
  # cat (not mv) keeps the file's permissions and any symlink to it.
  if cat "$tmp" >"$rc"; then
    rm -f "$tmp"
    record "PATH" installed "added $PREFIX/bin in $rc (open a new terminal to pick it up)"
  else
    rm -f "$tmp"
    record "PATH" failed "could not write $rc"
    return 1
  fi
}

step_path() {
  case ":$PATH:" in
    *":$PREFIX/bin:"*) ;;
    *) export PATH="$PREFIX/bin:$PATH" ;;
  esac
  if [[ "$OS" == "darwin" ]] && brew_path >/dev/null; then
    local bp
    bp="$(dirname "$(dirname "$(brew_path)")")"
    export PATH="$PREFIX/bin:$bp/opt/make/libexec/gnubin:$bp/opt/openssl@3/bin:$bp/bin:$PATH"
  fi
  if [[ "$MODIFY_PATH" -eq 0 ]]; then
    record "PATH" skipped "--no-modify-path: add $PREFIX/bin to PATH yourself"
    return 0
  fi
  ensure_path_block
}

# --- Docker ----------------------------------------------------------------------
docker_missing_hint() {
  if [[ "$WSL" -eq 2 ]]; then
    if [[ -e "$DOCKER_DESKTOP_EXE" ]]; then
      echo "Docker Desktop is installed on Windows but not available in this distro: open Docker Desktop > Settings > Resources > WSL integration, turn on this distro, then open a new terminal"
    else
      echo "install Docker Desktop for Windows (https://docs.docker.com/desktop/setup/install/windows-install/) and turn on WSL integration for this distro, or re-run with --install-docker-engine to install Docker Engine inside WSL2"
    fi
  elif [[ "$OS" == "darwin" ]]; then
    echo "install Docker Desktop for Mac (https://docs.docker.com/desktop/setup/install/mac-install/) and start it"
  elif [[ "$DISTRO_FAMILY" == "debian" ]]; then
    echo "re-run with --install-docker-engine, or install Docker Engine yourself (https://docs.docker.com/engine/install/)"
  else
    echo "install Docker Engine for $DISTRO (https://docs.docker.com/engine/install/)"
  fi
}

has_systemd() { [[ -d "$SYSTEMD_RUN_DIR" ]]; }
have_systemd_for_docker() { has_systemd && have systemctl; }

# Where the docker command comes from: Docker Desktop puts its CLI into WSL
# through /mnt/wsl/docker-desktop when WSL integration is on.
docker_cli_is_desktop() {
  local cli
  cli="$(command -v docker 2>/dev/null)" || return 1
  case "$(readlink -f "$cli" 2>/dev/null || echo "$cli")" in
    *docker-desktop* | /mnt/wsl/* | /mnt/[a-zA-Z]/*) return 0 ;;
  esac
  return 1
}

# What to do when the docker command exists but no daemon answers. The fix
# depends on who provides Docker and on whether systemd runs (WSL2 starts
# without systemd unless /etc/wsl.conf turns it on).
docker_daemon_hint() {
  if [[ "$OS" == "darwin" ]]; then
    echo "start Docker Desktop and wait until it says it is running"
  elif [[ "$WSL" -eq 2 ]] && docker_cli_is_desktop; then
    echo "start Docker Desktop on Windows and wait until it says it is running (WSL integration for this distro must stay on)"
  elif [[ "$WSL" -eq 2 ]] && has_systemd; then
    echo "run 'sudo systemctl start docker' (and 'sudo systemctl enable docker' to start it with WSL)"
  elif [[ "$WSL" -eq 2 ]]; then
    echo "this WSL distro runs without systemd, so systemctl can't start Docker. Either run 'sudo service docker start' (needed after every WSL restart), or turn systemd on: add '[boot]' and 'systemd=true' to /etc/wsl.conf, run 'wsl --shutdown' in PowerShell, reopen Ubuntu and run 'sudo systemctl enable --now docker'. Or use Docker Desktop for Windows with WSL integration instead"
  elif has_systemd; then
    echo "run 'sudo systemctl start docker' (and 'sudo systemctl enable docker' to start it at boot)"
  else
    echo "run 'sudo service docker start'"
  fi
}

install_docker_engine() {
  local key="$WORK_DIR/docker.asc" fprs arch
  if [[ "$WSL" -eq 2 ]] && docker_desktop_installed; then
    err "Docker Desktop is installed on Windows, so a second Docker Engine inside WSL would only compete with it. Turn on Docker Desktop > Settings > Resources > WSL integration for this distro instead, and open a new terminal."
    return 1
  fi
  if [[ "$DISTRO_FAMILY" != "debian" || -z "$DOCKER_REPO_OS" || -z "$DOCKER_CODENAME" ]]; then
    err "--install-docker-engine supports Ubuntu and Debian only"
    return 1
  fi
  confirm "Install Docker Engine from Docker's apt repository (needs sudo)?" || return 1
  if ! have gpg; then
    apt_install gnupg || return 1
  fi
  curl -fsSL --proto '=https' --tlsv1.2 --retry 3 -o "$key" \
    "https://download.docker.com/linux/$DOCKER_REPO_OS/gpg" || {
    err "could not download Docker's signing key"
    return 1
  }
  fprs="$(gpg --show-keys --with-colons "$key" 2>/dev/null | awk -F: '$1=="fpr"{print $10}')"
  case "$fprs" in
    *"$DOCKER_GPG_FINGERPRINT"*) ;;
    *)
      err "Docker's signing key does not have the expected fingerprint $DOCKER_GPG_FINGERPRINT; not installing"
      return 1
      ;;
  esac
  arch="$(dpkg --print-architecture)" || return 1
  as_root install -m 0755 -d /etc/apt/keyrings &&
    as_root install -m 0644 "$key" /etc/apt/keyrings/docker.asc || return 1
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' \
    "$arch" "$DOCKER_REPO_OS" "$DOCKER_CODENAME" |
    as_root tee /etc/apt/sources.list.d/docker.list >/dev/null || return 1
  apt_install docker-ce docker-ce-cli containerd.io docker-buildx-plugin || return 1
  if [[ "$(current_uid)" -ne 0 ]]; then
    as_root usermod -aG docker "$(id -un)" || warn "could not add $(id -un) to the docker group"
  fi
  if have_systemd_for_docker; then
    as_root systemctl enable --now docker
  else
    as_root service docker start || return 1
    if [[ "$WSL" -eq 2 ]]; then
      warn "this WSL distro runs without systemd: run 'sudo service docker start' after each WSL restart, or turn systemd on in /etc/wsl.conf ([boot] systemd=true) and run 'wsl --shutdown'"
    fi
  fi
}

step_docker() {
  local out version
  if [[ "$SKIP_DOCKER" -eq 1 ]]; then
    record docker skipped "--skip-docker"
    return 0
  fi
  if ! have docker; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
      if [[ "$INSTALL_DOCKER" -eq 1 ]]; then
        record docker would-install "Docker Engine from Docker's apt repository"
      else
        record docker failed "not found: $(docker_missing_hint)"
      fi
      return 0
    fi
    if [[ "$INSTALL_DOCKER" -eq 1 && "$OS" == "linux" ]]; then
      if install_docker_engine; then
        record docker installed "Docker Engine; log out and in (WSL: run 'wsl --shutdown' in PowerShell) so the docker group applies"
        return 0
      fi
      record docker failed "Docker Engine install did not finish (see the error above)"
      return 1
    fi
    record docker failed "not found: $(docker_missing_hint)"
    return 1
  fi
  if ! out="$(docker info --format '{{.ServerVersion}}' 2>&1)"; then
    case "$out" in
      *"permission denied"*)
        record docker failed "you can't use the Docker daemon yet: run 'sudo usermod -aG docker \$USER', then log out and in (WSL: 'wsl --shutdown' in PowerShell)"
        ;;
      *)
        record docker failed "the Docker daemon isn't running: $(docker_daemon_hint)"
        ;;
    esac
    return 1
  fi
  version="$(printf '%s\n' "$out" | extract_version)"
  if [[ -n "$version" ]] && ! version_ge "$version" "$DOCKER_MIN"; then
    record docker failed "Docker $version is too old: $DOCKER_MIN or newer is needed for BuildKit secrets"
    return 1
  fi
  local where shadow
  where="$(docker_operating_system)"
  if [[ "$(docker info --format '{{.CgroupVersion}}' 2>/dev/null)" == "1" ]]; then
    record docker failed "Docker $version (${where:-unknown}) uses cgroup v1, which current Kubernetes (and so kind) refuses to run on. $(cgroup_v1_fix "$WSL")"
    return 1
  fi
  shadow="$(local_engine_shadowing_desktop "$WSL")"
  if [[ -n "$shadow" ]]; then
    record "docker engine" warning "$shadow"
  fi
  record docker ok "Docker ${version:-$out}${where:+ ($where)}"
}

# --- Project dependencies --------------------------------------------------------
npm_install_needed() {
  local dir="$1"
  [[ ! -f "$dir/node_modules/.package-lock.json" || "$dir/package-lock.json" -nt "$dir/node_modules/.package-lock.json" ]]
}

step_project_deps() {
  local dir
  if [[ "$SKIP_PROJECT" -eq 1 ]]; then
    record "project deps" skipped "--skip-project-deps"
    return 0
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    record "project deps" would-install "uv python install $PYTHON_VERSION; uv sync in backend; npm ci in frontend and scripts/tests"
    return 0
  fi

  if ! have uv; then
    record "python $PYTHON_VERSION" failed "uv is not available"
  elif uv python find "$PYTHON_VERSION" >/dev/null 2>&1; then
    record "python $PYTHON_VERSION" ok "$(uv python find "$PYTHON_VERSION")"
  elif uv python install "$PYTHON_VERSION"; then
    record "python $PYTHON_VERSION" installed "managed by uv"
  else
    record "python $PYTHON_VERSION" failed "uv python install $PYTHON_VERSION did not succeed"
  fi

  if ! have uv; then
    record "backend deps" failed "uv is not available"
  elif (cd "$REPO_ROOT/backend" && uv sync --frozen --python "$PYTHON_VERSION"); then
    record "backend deps" ok "uv sync (backend/.venv matches uv.lock)"
  else
    record "backend deps" failed "uv sync --frozen failed in backend/"
  fi

  for dir in frontend scripts/tests; do
    if ! have npm; then
      record "$dir deps" failed "npm is not available"
    elif ! npm_install_needed "$REPO_ROOT/$dir"; then
      record "$dir deps" ok "node_modules up to date"
    elif (cd "$REPO_ROOT/$dir" && npm ci --no-audit --no-fund); then
      record "$dir deps" installed "npm ci"
    else
      record "$dir deps" failed "npm ci failed in $dir/"
    fi
  done
}

# --- Main ------------------------------------------------------------------------
# Checks on the checkout itself, before anything is installed.
# On WSL a repository under /mnt/<drive> is refused (unless
# --allow-windows-drive), with an offer to copy it into WSL; a checkout that
# is behind GitHub is a warning in the summary.
check_checkout() {
  local behind answer=""
  if [[ "$WSL" -eq 2 ]] && on_windows_drive "$REPO_ROOT"; then
    if [[ "$ALLOW_WINDOWS_DRIVE" -eq 1 ]]; then
      record "repo location" warning "$(windows_drive_message "$REPO_ROOT")"
    else
      err "$(windows_drive_message "$REPO_ROOT")"
      if [[ "$DRY_RUN" -eq 0 && -t 0 ]]; then
        read -r -p "Copy the repository to ~/athena inside WSL now? [Y/n] " answer || answer=n
        if [[ -z "$answer" || "$answer" == [yY]* ]]; then
          "$REPO_ROOT/scripts/move-to-wsl.sh" || return 1
        fi
      fi
      return 1
    fi
  fi
  if [[ "$CHECK_UPDATES" -eq 1 ]]; then
    behind="$(checkout_behind_count "$REPO_ROOT")"
    if [[ -n "$behind" && "$behind" -gt 0 ]]; then
      record "repo version" warning "$(checkout_behind_message "$behind")"
    fi
  fi
  return 0
}

cleanup() {
  [[ -n "$WORK_DIR" && -d "$WORK_DIR" ]] && rm -rf "$WORK_DIR"
  return 0
}

main() {
  local tool rc=0 failures
  parse_args "$@" || return $?
  REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  detect_platform || return 1
  info "Setting up Athena's development tools on $(describe_platform)$([[ "$DRY_RUN" -eq 1 ]] && echo ' (dry run: nothing will change)')"
  check_checkout || return 1

  if [[ "$DRY_RUN" -eq 0 ]]; then
    mkdir -p "$PREFIX/bin" || die "could not create $PREFIX/bin"
    WORK_DIR="$(mktemp -d)" || die "could not create a temporary folder"
    trap cleanup EXIT
  fi

  step_system_packages || true
  check_make || true
  step_path || true
  for tool in $TOOLS; do
    ensure_tool "$tool" || true
  done
  step_docker || true
  step_project_deps || true

  print_summary
  failures="$(failure_count)"
  if [[ "$failures" -gt 0 ]]; then
    err "$failures item(s) need attention (see above). Fix them and run this script again; finished steps are skipped."
    rc=1
  elif [[ "$DRY_RUN" -eq 1 ]]; then
    info "Dry run finished. Run again without --dry-run to install."
  else
    info "All set. Open a new terminal (or run: export PATH=\"$PREFIX/bin:\$PATH\"), then: make up && make smoke"
  fi
  return "$rc"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  set -Eeuo pipefail
  main "$@"
fi
