#!/usr/bin/env bats
# Stubs are defined as functions and called indirectly, and stub bodies are
# single-quoted on purpose so they expand when the stub runs.
# shellcheck disable=SC2016,SC2030,SC2031,SC2329
# Tests for scripts/setup-dev.sh. The script is sourced (main does not run),
# and uname, curl, docker and friends are replaced by stubs, so nothing here
# touches the network or the machine outside a temporary folder.

bats_require_minimum_version 1.5.0

SCRIPT="$BATS_TEST_DIRNAME/../setup-dev.sh"

setup() {
  TMP="$(mktemp -d)"
  STUB="$TMP/stub"
  mkdir -p "$STUB"
  export HOME="$TMP/home"
  mkdir -p "$HOME"
  export FAKE_KERNEL=Linux FAKE_MACHINE=x86_64
  make_stub uname 'case "$1" in -s) echo "$FAKE_KERNEL" ;; -m) echo "$FAKE_MACHINE" ;; esac'
  PATH="$STUB:$PATH"
  export ATHENA_OS_RELEASE_FILE="$TMP/os-release"
  export ATHENA_PROC_VERSION_FILE="$TMP/proc-version"
  export ATHENA_DOCKER_DESKTOP_EXE="$TMP/no-docker-desktop.exe"
  export ATHENA_SYSTEMD_RUN_DIR="$TMP/run-systemd" # absent: no systemd
  # shellcheck source=../setup-dev.sh
  source "$SCRIPT"
  PREFIX="$TMP/prefix"
  mkdir -p "$PREFIX/bin"
  WORK_DIR="$TMP/work"
  mkdir -p "$WORK_DIR"
  OS=linux ARCH=amd64 DISTRO=ubuntu DISTRO_FAMILY=debian WSL=0
}

teardown() {
  rm -rf "$TMP"
}

make_stub() {
  printf '#!/usr/bin/env bash\n%s\n' "$2" >"$STUB/$1"
  chmod +x "$STUB/$1"
}

os_release() {
  printf '%s\n' "$@" >"$ATHENA_OS_RELEASE_FILE"
}

ubuntu_release() {
  os_release 'PRETTY_NAME="Ubuntu 24.04.3 LTS"' 'ID=ubuntu' 'ID_LIKE=debian' \
    'VERSION_CODENAME=noble' 'UBUNTU_CODENAME=noble'
}

status_of() {
  local i
  for ((i = 0; i < ${#RESULT_NAMES[@]}; i++)); do
    [[ "${RESULT_NAMES[i]}" == "$1" ]] && echo "${RESULT_STATUS[i]}"
  done
}

detail_of() {
  local i
  for ((i = 0; i < ${#RESULT_NAMES[@]}; i++)); do
    [[ "${RESULT_NAMES[i]}" == "$1" ]] && echo "${RESULT_DETAIL[i]}"
  done
}

# --- Platform detection ------------------------------------------------------

@test "detects native Ubuntu on amd64" {
  ubuntu_release
  echo "Linux version 6.8.0-45-generic (buildd@lcy02-amd64)" >"$ATHENA_PROC_VERSION_FILE"
  detect_platform
  [ "$OS" = linux ] && [ "$ARCH" = amd64 ] && [ "$WSL" -eq 0 ]
  [ "$DISTRO" = ubuntu ] && [ "$DISTRO_FAMILY" = debian ]
  [ "$DOCKER_REPO_OS" = ubuntu ] && [ "$DOCKER_CODENAME" = noble ]
}

@test "detects Ubuntu under WSL2" {
  ubuntu_release
  echo "Linux version 6.6.87.2-microsoft-standard-WSL2 (root@builder)" >"$ATHENA_PROC_VERSION_FILE"
  detect_platform
  [ "$WSL" -eq 2 ]
  [ "$(describe_platform)" = "ubuntu (WSL2) linux/amd64" ]
}

@test "refuses WSL1 and says how to convert to WSL2" {
  ubuntu_release
  echo "Linux version 4.4.0-19041-Microsoft (Microsoft@Microsoft.com)" >"$ATHENA_PROC_VERSION_FILE"
  run detect_platform
  [ "$status" -eq 1 ]
  [[ "$output" == *"WSL1"* && "$output" == *"wsl --set-version"* ]]
}

@test "detects Debian and uses its own codename for Docker's repository" {
  os_release 'ID=debian' 'VERSION_CODENAME=trixie'
  detect_platform
  [ "$DISTRO_FAMILY" = debian ] && [ "$DOCKER_REPO_OS" = debian ] && [ "$DOCKER_CODENAME" = trixie ]
}

@test "treats an Ubuntu derivative as Ubuntu, using UBUNTU_CODENAME" {
  os_release 'ID=linuxmint' 'ID_LIKE="ubuntu debian"' 'VERSION_CODENAME=xia' 'UBUNTU_CODENAME=noble'
  detect_platform
  [ "$DISTRO" = linuxmint ] && [ "$DISTRO_FAMILY" = debian ]
  [ "$DOCKER_REPO_OS" = ubuntu ] && [ "$DOCKER_CODENAME" = noble ]
}

@test "detects macOS on Apple silicon" {
  FAKE_KERNEL=Darwin FAKE_MACHINE=arm64
  detect_platform
  [ "$OS" = darwin ] && [ "$ARCH" = arm64 ] && [ "$DISTRO_FAMILY" = macos ]
}

@test "maps aarch64 to arm64" {
  ubuntu_release
  FAKE_MACHINE=aarch64
  detect_platform
  [ "$ARCH" = arm64 ]
}

@test "refuses native Windows shells and points to WSL2" {
  FAKE_KERNEL=MINGW64_NT-10.0-26100
  run detect_platform
  [ "$status" -eq 1 ]
  [[ "$output" == *"wsl --install"* ]]
}

@test "refuses an unsupported CPU" {
  FAKE_MACHINE=riscv64
  run detect_platform
  [ "$status" -eq 1 ]
  [[ "$output" == *"unsupported CPU architecture: riscv64"* ]]
}

@test "refuses an unsupported operating system" {
  FAKE_KERNEL=FreeBSD
  run detect_platform
  [ "$status" -eq 1 ]
  [[ "$output" == *"unsupported operating system: FreeBSD"* ]]
}

@test "an other Linux distribution is detected as 'other'" {
  os_release 'ID=fedora' 'VERSION_ID=43'
  detect_platform
  [ "$DISTRO" = fedora ] && [ "$DISTRO_FAMILY" = other ] && [ -z "$DOCKER_REPO_OS" ]
}

@test "a missing os-release file does not crash detection" {
  rm -f "$ATHENA_OS_RELEASE_FILE"
  detect_platform
  [ "$DISTRO" = unknown ] && [ "$DISTRO_FAMILY" = other ]
}

# --- Versions and checksums -----------------------------------------------------

@test "version_ge compares numerically, not as text" {
  version_ge 1.10.0 1.9.0
  version_ge 0.33.0 0.33.0
  version_ge v24.23.0 24.0.0
  version_ge 1.4 1.1.0
  run ! version_ge 0.9.9 0.24.0
  run ! version_ge 22.23.5 24.0.0
  run ! version_ge 1.33.0-rc.1 1.34.0
}

@test "extract_version finds the version in each tool's output" {
  [ "$(echo 'kind v0.33.0 go1.25.4 linux/amd64' | extract_version)" = 0.33.0 ]
  [ "$(echo 'Client Version: v1.37.3' | extract_version)" = 1.37.3 ]
  [ "$(echo 'uv 0.13.13 (abc 2026-11-30)' | extract_version)" = 0.13.13 ]
  [ "$(echo 'v24.23.0' | extract_version)" = 24.23.0 ]
  [ -z "$(echo '(devel)' | extract_version)" ]
}

@test "every tool has a pinned checksum and URL for all four platforms" {
  for tool in $TOOLS; do
    for os in linux darwin; do
      for arch in amd64 arm64; do
        sha="$(tool_checksum "$tool" "$os" "$arch")"
        [[ "$sha" =~ ^[0-9a-f]{64}$ ]] || { echo "bad checksum for $tool $os $arch"; return 1; }
        url="$(tool_url "$tool" "$os" "$arch")"
        [[ "$url" == https://* ]] || { echo "bad url for $tool $os $arch"; return 1; }
      done
    done
  done
}

@test "no two platforms share a checksum (catches copy-paste mistakes)" {
  all=""
  for tool in $TOOLS; do
    for os in linux darwin; do
      for arch in amd64 arm64; do all="$all$(tool_checksum "$tool" "$os" "$arch")"$'\n'; done
    done
  done
  [ "$(printf '%s' "$all" | sort | uniq -d | wc -l)" -eq 0 ]
}

@test "download URLs use each publisher's platform names" {
  [[ "$(tool_url uv linux arm64)" == */uv-aarch64-unknown-linux-gnu.tar.gz ]]
  [[ "$(tool_url uv darwin amd64)" == */uv-x86_64-apple-darwin.tar.gz ]]
  [[ "$(tool_url node linux amd64)" == */node-v24.23.0-linux-x64.tar.xz ]]
  [[ "$(tool_url kubectl darwin arm64)" == */v1.37.3/bin/darwin/arm64/kubectl ]]
  [[ "$(tool_url age linux amd64)" == */age-v1.4.0-linux-amd64.tar.gz ]]
}

@test "an unknown tool or platform has no checksum" {
  run tool_checksum kind windows amd64
  [ "$status" -ne 0 ]
  run tool_checksum helm linux amd64
  [ "$status" -ne 0 ]
}

# --- Downloads ------------------------------------------------------------------

@test "a download whose checksum matches is kept" {
  curl() { local o; while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done; printf 'payload' >"$o"; }
  printf 'payload' >"$TMP/expected"
  sha="$(sha256_of "$TMP/expected")"
  download_verified https://example.invalid/f "$TMP/f" "$sha"
  [ "$(cat "$TMP/f")" = payload ]
  [ ! -e "$TMP/f.part" ]
}

@test "a checksum mismatch fails and leaves nothing behind" {
  curl() { local o; while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done; printf 'tampered' >"$o"; }
  run download_verified https://example.invalid/f "$TMP/f" "$(printf '0%.0s' {1..64})"
  [ "$status" -eq 1 ]
  [[ "$output" == *"checksum mismatch"* && "$output" == *"Nothing was installed"* ]]
  [ ! -e "$TMP/f" ] && [ ! -e "$TMP/f.part" ]
}

@test "a failed download fails cleanly" {
  curl() { local o; while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done; printf 'partial' >"$o"; return 22; }
  run download_verified https://example.invalid/f "$TMP/f" "$(printf 'a%.0s' {1..64})"
  [ "$status" -eq 1 ]
  [[ "$output" == *"download failed"* ]]
  [ ! -e "$TMP/f" ] && [ ! -e "$TMP/f.part" ]
}

@test "a missing or malformed pinned checksum refuses to download" {
  curl() { echo "curl must not run" >&2; return 1; }
  run download_verified https://example.invalid/f "$TMP/f" ""
  [ "$status" -eq 1 ]
  [[ "$output" == *"no valid pinned checksum"* && "$output" != *"curl must not run"* ]]
}

# --- Tool installs --------------------------------------------------------------

@test "a suitable tool already on PATH is left alone" {
  make_stub kind 'echo "kind v0.30.0 go1.24 linux/amd64"'
  install_tool() { echo "install_tool must not run" >&2; return 1; }
  ensure_tool kind
  [ "$(status_of kind)" = ok ]
  [[ "$(detail_of kind)" == "0.30.0 at $STUB/kind" ]]
}

@test "the pinned version already in PREFIX is left alone, even with --force" {
  FORCE=1
  printf '#!/bin/sh\necho "kind v%s go linux/amd64"\n' "$KIND_VERSION" >"$PREFIX/bin/kind"
  chmod +x "$PREFIX/bin/kind"
  install_tool() { echo "install_tool must not run" >&2; return 1; }
  ensure_tool kind
  [ "$(status_of kind)" = ok ]
}

@test "a tool that is too old is replaced by the pinned version in PREFIX" {
  make_stub kind 'echo "kind v0.11.1 go1.16 linux/amd64"'
  curl() {
    local o; while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done
    printf '#!/bin/sh\necho "kind v%s go linux/amd64"\n' "$KIND_VERSION" >"$o"
  }
  printf '#!/bin/sh\necho "kind v%s go linux/amd64"\n' "$KIND_VERSION" >"$TMP/expected"
  fake="$(sha256_of "$TMP/expected")"
  tool_checksum() { echo "$fake"; }
  run ensure_tool kind
  [ "$status" -eq 0 ]
  [[ "$output" == *"older than $KIND_MIN"* ]]
  [ -x "$PREFIX/bin/kind" ]
  [ "$("$PREFIX/bin/kind" version | extract_version)" = "$KIND_VERSION" ]
  [ -z "$(find "$PREFIX/bin" -name '.*.tmp.*')" ] # no temp files left
}

@test "a binary that installs but reports the wrong version is a failure" {
  FORCE=1
  install_tool() { printf '#!/bin/sh\necho "kind v0.1.0"\n' >"$PREFIX/bin/kind"; chmod +x "$PREFIX/bin/kind"; }
  ensure_tool kind || true
  [ "$(status_of kind)" = failed ]
  [[ "$(detail_of kind)" == *"reports '0.1.0' instead of $KIND_VERSION"* ]]
}

@test "a failed install is recorded and does not stop the other steps" {
  FORCE=1
  install_tool() { return 1; }
  ensure_tool kind || true
  ensure_tool kubectl || true
  [ "$(status_of kind)" = failed ] && [ "$(status_of kubectl)" = failed ]
  [ "$(failure_count)" -eq 2 ]
}

@test "dry run reports what it would install and writes nothing" {
  FORCE=1 DRY_RUN=1
  install_tool() { echo "install_tool must not run" >&2; return 1; }
  ensure_tool node
  [ "$(status_of node)" = would-install ]
  [ -z "$(ls -A "$PREFIX/bin")" ]
}

@test "Node is unpacked under PREFIX/lib with node, npm and npx linked" {
  name="node-v$NODE_VERSION-linux-x64"
  mkdir -p "$TMP/src/$name/bin"
  printf '#!/bin/sh\necho v%s\n' "$NODE_VERSION" >"$TMP/src/$name/bin/node"
  touch "$TMP/src/$name/bin/npm" "$TMP/src/$name/bin/npx"
  chmod +x "$TMP/src/$name/bin/"*
  tar -cJf "$TMP/node.tar.xz" -C "$TMP/src" "$name"
  mkdir -p "$TMP/extract"
  install_node "$TMP/node.tar.xz" "$TMP/extract"
  [ -L "$PREFIX/bin/node" ] && [ -L "$PREFIX/bin/npm" ] && [ -L "$PREFIX/bin/npx" ]
  [ "$("$PREFIX/bin/node" --version)" = "v$NODE_VERSION" ]
}

# --- System packages and make ---------------------------------------------------

@test "apt is not called when every package is present" {
  dpkg-query() { echo "install ok installed"; }
  apt_install() { echo "apt must not run" >&2; return 1; }
  step_system_packages
  [ "$(status_of "system packages")" = ok ]
}

@test "missing packages without confirmation fail with the exact command to run" {
  dpkg-query() { [ "${*: -1}" = xz-utils ] && return 1; echo "install ok installed"; }
  apt_install() { echo "apt must not run" >&2; return 1; }
  step_system_packages </dev/null || true
  [ "$(status_of "system packages")" = failed ]
  [[ "$(detail_of "system packages")" == *"sudo apt-get install xz-utils"* ]]
}

@test "missing packages are installed with --yes" {
  ASSUME_YES=1
  dpkg-query() { [ "${*: -1}" = make ] && return 1; echo "install ok installed"; }
  apt_install() { echo "$*" >"$TMP/apt-args"; }
  step_system_packages
  [ "$(status_of "system packages")" = installed ]
  [ "$(cat "$TMP/apt-args")" = make ]
}

@test "without root or sudo, the root step explains what is needed" {
  current_uid() { echo 1000; }
  have() { [ "$1" != sudo ] && command -v "$1" >/dev/null 2>&1; }
  run as_root apt-get install make
  [ "$status" -eq 1 ]
  [[ "$output" == *"install sudo, or run this script as root"* ]]
}

@test "another distribution lists what to install with its package manager" {
  DISTRO=fedora DISTRO_FAMILY=other
  have() { [ "$1" != xz ] && command -v "$1" >/dev/null 2>&1; }
  step_system_packages || true
  [ "$(status_of "system packages")" = failed ]
  [[ "$(detail_of "system packages")" == *"your package manager: xz"* ]]
}

@test "macOS without Homebrew points to brew.sh" {
  OS=darwin DISTRO=macos DISTRO_FAMILY=macos
  brew_path() { return 1; }
  step_system_packages || true
  [ "$(status_of "system packages")" = failed ]
  [[ "$(detail_of "system packages")" == *"https://brew.sh"* ]]
}

@test "macOS installs only the missing Homebrew packages" {
  OS=darwin DISTRO=macos DISTRO_FAMILY=macos ASSUME_YES=1
  make_stub brew 'if [ "$1" = list ]; then [ "$3" = bash ]; else echo "$*" >"'"$TMP"'/brew-args"; fi'
  brew_path() { echo "$STUB/brew"; }
  step_system_packages
  [ "$(status_of "system packages")" = installed ]
  [ "$(cat "$TMP/brew-args")" = "install make openssl@3" ]
}

@test "the macOS make 3.81 is not accepted; GNU make 4 is" {
  make_stub make 'echo "GNU Make 3.81"'
  have() { [ "$1" = make ]; }
  check_make || true
  [ "$(status_of "GNU make")" = failed ]
  RESULT_NAMES=() RESULT_STATUS=() RESULT_DETAIL=()
  make_stub gmake 'echo "GNU Make 4.4.1"'
  have() { [ "$1" = make ] || [ "$1" = gmake ]; }
  check_make
  [ "$(status_of "GNU make")" = ok ]
}

# --- PATH -----------------------------------------------------------------------

@test "the PATH block is added once, however many times the script runs" {
  SHELL=/bin/bash
  echo 'alias ll="ls -l"' >"$HOME/.bashrc"
  ensure_path_block
  ensure_path_block
  ensure_path_block
  [ "$(grep -c "$PATH_MARKER_BEGIN" "$HOME/.bashrc")" -eq 1 ]
  grep -q 'alias ll' "$HOME/.bashrc"
  grep -qF "export PATH=\"$PREFIX/bin:\$PATH\"" "$HOME/.bashrc"
  [ "${RESULT_STATUS[*]}" = "installed ok ok" ]
}

@test "a block from an earlier run with another prefix is replaced, not duplicated" {
  SHELL=/bin/zsh
  printf '%s\nexport PATH="/old/bin:$PATH"\n%s\nexport EDITOR=vim\n' "$PATH_MARKER_BEGIN" "$PATH_MARKER_END" >"$HOME/.zshrc"
  ensure_path_block
  [ "$(grep -c "$PATH_MARKER_BEGIN" "$HOME/.zshrc")" -eq 1 ]
  run ! grep -q /old/bin "$HOME/.zshrc"
  grep -q 'EDITOR=vim' "$HOME/.zshrc"
}

@test "the start-up file follows the user's shell" {
  SHELL=/bin/zsh; [ "$(shell_rc_file)" = "$HOME/.zshrc" ]
  SHELL=/bin/bash; [ "$(shell_rc_file)" = "$HOME/.bashrc" ]
  OS=darwin; [ "$(shell_rc_file)" = "$HOME/.bash_profile" ]
  SHELL=/usr/bin/fish; [ "$(shell_rc_file)" = "$HOME/.profile" ]
}

@test "--no-modify-path leaves start-up files alone" {
  MODIFY_PATH=0 SHELL=/bin/bash
  step_path
  [ ! -e "$HOME/.bashrc" ]
  [ "$(status_of PATH)" = skipped ]
}

# --- Docker ---------------------------------------------------------------------

@test "a running Docker passes" {
  make_stub docker 'echo 29.1.2'
  step_docker
  [ "$(status_of docker)" = ok ]
}

@test "WSL2 with Docker Desktop installed but not integrated says how to turn it on" {
  WSL=2
  touch "$ATHENA_DOCKER_DESKTOP_EXE"
  DOCKER_DESKTOP_EXE="$ATHENA_DOCKER_DESKTOP_EXE"
  have() { [ "$1" != docker ] && command -v "$1" >/dev/null 2>&1; }
  step_docker || true
  [ "$(status_of docker)" = failed ]
  [[ "$(detail_of docker)" == *"WSL integration"* ]]
}

@test "WSL2 without Docker offers Docker Desktop or --install-docker-engine" {
  WSL=2
  have() { [ "$1" != docker ] && command -v "$1" >/dev/null 2>&1; }
  step_docker || true
  [[ "$(detail_of docker)" == *"Docker Desktop for Windows"* && "$(detail_of docker)" == *"--install-docker-engine"* ]]
}

@test "macOS without Docker points to Docker Desktop for Mac" {
  OS=darwin DISTRO_FAMILY=macos
  have() { [ "$1" != docker ] && command -v "$1" >/dev/null 2>&1; }
  step_docker || true
  [[ "$(detail_of docker)" == *"Docker Desktop for Mac"* ]]
}

@test "--install-docker-engine installs Docker when it is missing" {
  INSTALL_DOCKER=1
  have() { [ "$1" != docker ] && command -v "$1" >/dev/null 2>&1; }
  install_docker_engine() { return 0; }
  step_docker
  [ "$(status_of docker)" = installed ]
}

@test "Docker's signing key must have the pinned fingerprint" {
  ASSUME_YES=1 DOCKER_REPO_OS=ubuntu DOCKER_CODENAME=noble
  curl() { local o; while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done; echo key >"$o"; }
  gpg() { echo "fpr:::::::::0000000000000000000000000000000000000000:"; }
  as_root() { echo "as_root must not run" >&2; return 1; }
  run install_docker_engine
  [ "$status" -eq 1 ]
  [[ "$output" == *"expected fingerprint"* && "$output" != *"as_root must not run"* ]]
}

@test "--install-docker-engine refuses other distributions" {
  DISTRO_FAMILY=other DOCKER_REPO_OS=""
  run install_docker_engine
  [ "$status" -eq 1 ]
  [[ "$output" == *"Ubuntu and Debian only"* ]]
}

@test "Docker without permission explains the docker group" {
  make_stub docker 'echo "permission denied while trying to connect to the Docker daemon socket" >&2; exit 1'
  step_docker || true
  [ "$(status_of docker)" = failed ]
  [[ "$(detail_of docker)" == *"usermod -aG docker"* ]]
}

@test "a stopped Docker daemon says how to start it" {
  make_stub docker 'echo "Cannot connect to the Docker daemon. Is the docker daemon running?" >&2; exit 1'
  step_docker || true
  [[ "$(detail_of docker)" == *"isn't running"* ]]
}

stopped_docker_stub() {
  make_stub docker 'echo "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?" >&2; exit 1'
}

@test "WSL2 without systemd: never suggests systemctl, explains service and wsl.conf" {
  WSL=2
  stopped_docker_stub
  step_docker || true
  d="$(detail_of docker)"
  [[ "$d" == *"without systemd"* && "$d" == *"sudo service docker start"* ]]
  [[ "$d" == *"/etc/wsl.conf"* && "$d" == *"wsl --shutdown"* ]]
  [[ "$d" != *"run 'sudo systemctl start docker'"* ]]
}

@test "WSL2 with systemd suggests systemctl" {
  WSL=2
  mkdir -p "$ATHENA_SYSTEMD_RUN_DIR"
  stopped_docker_stub
  step_docker || true
  [[ "$(detail_of docker)" == *"sudo systemctl start docker"* ]]
  [[ "$(detail_of docker)" != *"service docker start"* ]]
}

@test "WSL2 with Docker Desktop's CLI says to start Docker Desktop on Windows" {
  WSL=2
  mkdir -p "$TMP/mnt/wsl/docker-desktop/cli-tools/usr/bin"
  printf '#!/usr/bin/env bash\necho "Cannot connect to the Docker daemon" >&2; exit 1\n' \
    >"$TMP/mnt/wsl/docker-desktop/cli-tools/usr/bin/docker"
  chmod +x "$TMP/mnt/wsl/docker-desktop/cli-tools/usr/bin/docker"
  ln -s "$TMP/mnt/wsl/docker-desktop/cli-tools/usr/bin/docker" "$STUB/docker"
  step_docker || true
  [[ "$(detail_of docker)" == *"start Docker Desktop on Windows"* ]]
  [[ "$(detail_of docker)" != *"systemctl"* ]]
}

@test "Linux without systemd suggests service, with systemd suggests systemctl" {
  stopped_docker_stub
  step_docker || true
  [[ "$(detail_of docker)" == *"sudo service docker start"* ]]
  RESULT_NAMES=() RESULT_STATUS=() RESULT_DETAIL=()
  mkdir -p "$ATHENA_SYSTEMD_RUN_DIR"
  step_docker || true
  [[ "$(detail_of docker)" == *"sudo systemctl start docker"* ]]
}

@test "macOS with Docker stopped says to start Docker Desktop" {
  OS=darwin DISTRO_FAMILY=macos
  stopped_docker_stub
  step_docker || true
  [[ "$(detail_of docker)" == *"start Docker Desktop"* && "$(detail_of docker)" != *"systemctl"* ]]
}

@test "Docker Engine install without systemd starts it with service" {
  WSL=2 ASSUME_YES=1 DOCKER_REPO_OS=ubuntu DOCKER_CODENAME=noble
  curl() { local o; while [ $# -gt 0 ]; do [ "$1" = -o ] && o="$2"; shift; done; echo key >"$o"; }
  gpg() { echo "fpr:::::::::$DOCKER_GPG_FINGERPRINT:"; }
  dpkg() { echo amd64; }
  apt_install() { :; }
  as_root() { echo "$*" >>"$TMP/root-cmds"; [ "$1" = tee ] && cat >/dev/null; return 0; }
  run install_docker_engine
  [ "$status" -eq 0 ]
  [[ "$output" == *"/etc/wsl.conf"* ]]
  grep -q '^service docker start$' "$TMP/root-cmds"
  run ! grep -q systemctl "$TMP/root-cmds"
}

@test "on WSL, a repository on the Windows drive is refused with the move command" {
  WSL=2 REPO_ROOT=/mnt/c/users/me/repos/athena CHECK_UPDATES=0
  run check_checkout </dev/null
  [ "$status" -eq 1 ]
  [[ "$output" == *"Windows drive"* && "$output" == *"scripts/move-to-wsl.sh"* ]]
}

@test "--allow-windows-drive turns the refusal into a summary warning" {
  WSL=2 REPO_ROOT=/mnt/d/athena CHECK_UPDATES=0
  parse_args --allow-windows-drive
  check_checkout
  [ "$(status_of "repo location")" = warning ]
  [ "$(failure_count)" -eq 0 ]
}

@test "a repository inside WSL, or /mnt outside WSL, is fine" {
  WSL=2 REPO_ROOT=/home/me/athena CHECK_UPDATES=0
  check_checkout
  WSL=0 REPO_ROOT=/mnt/c/athena
  check_checkout
  [ "${#RESULT_NAMES[@]}" -eq 0 ]
}

@test "a checkout behind GitHub is a summary warning" {
  git init -q --bare "$TMP/upstream.git"
  git clone -q "$TMP/upstream.git" "$TMP/work" 2>/dev/null
  git -C "$TMP/work" -c user.name=t -c user.email=t@t commit -q --allow-empty -m one
  git -C "$TMP/work" push -q origin HEAD 2>/dev/null
  git clone -q "$TMP/upstream.git" "$TMP/checkout"
  for m in two three; do git -C "$TMP/work" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "$m"; done
  git -C "$TMP/work" push -q origin HEAD 2>/dev/null
  REPO_ROOT="$TMP/checkout"
  check_checkout
  [ "$(status_of "repo version")" = warning ]
  [[ "$(detail_of "repo version")" == *"2 commit(s) behind"* ]]
}

@test "the update check is silent when it can't tell" {
  REPO_ROOT="$TMP"
  check_checkout
  [ "${#RESULT_NAMES[@]}" -eq 0 ]
}

@test "move-to-wsl copies the repository, keeps the branch and remote, skips secrets" {
  git init -q --bare "$TMP/upstream.git"
  git clone -q "$TMP/upstream.git" "$TMP/src" 2>/dev/null
  mkdir -p "$TMP/src/scripts" "$TMP/src/infra/kind/.secrets"
  cp "$BATS_TEST_DIRNAME/../move-to-wsl.sh" "$TMP/src/scripts/"
  printf '.secrets/\n' >"$TMP/src/.gitignore"
  echo key >"$TMP/src/infra/kind/.secrets/encryption-config.yaml"
  git -C "$TMP/src" checkout -q -b feature
  git -C "$TMP/src" add -A
  git -C "$TMP/src" -c user.name=t -c user.email=t@t commit -q -m init
  git -C "$TMP/src" push -q origin feature 2>/dev/null
  git -C "$TMP/src" branch -q --set-upstream-to=origin/feature
  run "$TMP/src/scripts/move-to-wsl.sh" "$TMP/home/athena"
  [ "$status" -eq 0 ]
  [ "$(git -C "$TMP/home/athena" rev-parse --abbrev-ref HEAD)" = feature ]
  [ "$(git -C "$TMP/home/athena" remote get-url origin)" = "$TMP/upstream.git" ]
  [ ! -e "$TMP/home/athena/infra/kind/.secrets" ]
  [[ "$output" == *"cd $TMP/home/athena && make setup && make up"* ]]
  run "$TMP/src/scripts/move-to-wsl.sh" "$TMP/home/athena"
  [ "$status" -eq 1 ]
  [[ "$output" == *"already exists"* ]]
  run "$TMP/src/scripts/move-to-wsl.sh" /mnt/c/users/me/athena
  [ "$status" -eq 1 ]
  [[ "$output" == *"Windows drive too"* ]]
}

@test "Docker Desktop on cgroup v1 gets the .wslconfig fix, not 'use Docker Desktop'" {
  WSL=2
  touch "$ATHENA_DOCKER_DESKTOP_EXE"
  make_stub docker 'case "$*" in *CgroupVersion*) echo 1 ;; *OperatingSystem*) echo "Docker Desktop" ;; *) echo 29.10.1 ;; esac'
  step_docker || true
  d="$(detail_of docker)"
  [ "$(status_of docker)" = failed ]
  [[ "$d" == *"(Docker Desktop) uses cgroup v1"* && "$d" == *"kernelCommandLine = cgroup_no_v1=all"* && "$d" == *"wsl --shutdown"* ]]
  [[ "$d" != *"or use Docker Desktop"* && "$d" != *"systemd=true"* ]]
}

@test "a local engine on cgroup v1 next to Docker Desktop says how to switch" {
  WSL=2
  touch "$ATHENA_DOCKER_DESKTOP_EXE"
  make_stub docker 'case "$*" in *CgroupVersion*) echo 1 ;; *OperatingSystem*) echo "Ubuntu 20.04.6 LTS" ;; *) echo 29.10.1 ;; esac'
  step_docker || true
  d="$(detail_of docker)"
  [[ "$d" == *"Docker Engine installed inside this WSL distro"* && "$d" == *"sudo service docker stop"* && "$d" == *"docker context use default"* ]]
}

@test "a local engine on cgroup v1 without Docker Desktop gets the WSL fixes" {
  WSL=2
  make_stub docker 'case "$*" in *CgroupVersion*) echo 1 ;; *OperatingSystem*) echo "Ubuntu 24.04 LTS" ;; *) echo 29.10.1 ;; esac'
  step_docker || true
  [[ "$(detail_of docker)" == *"systemd=true"* && "$(detail_of docker)" == *"cgroup_no_v1=all"* ]]
}

@test "cgroup v1 on plain Linux names the kernel option" {
  make_stub docker 'case "$*" in *CgroupVersion*) echo 1 ;; *) echo 29.10.1 ;; esac'
  step_docker || true
  [[ "$(detail_of docker)" == *"systemd.unified_cgroup_hierarchy=1"* ]]
}

@test "Docker on cgroup v2 passes and says which Docker answered" {
  make_stub docker 'case "$*" in *CgroupVersion*) echo 2 ;; *OperatingSystem*) echo "Docker Desktop" ;; *) echo 29.10.1 ;; esac'
  step_docker
  [ "$(status_of docker)" = ok ]
  [ "$(detail_of docker)" = "Docker 29.10.1 (Docker Desktop)" ]
}

@test "a working local engine that hides Docker Desktop is a warning" {
  WSL=2
  touch "$ATHENA_DOCKER_DESKTOP_EXE"
  make_stub docker 'case "$*" in *CgroupVersion*) echo 2 ;; *OperatingSystem*) echo "Ubuntu 20.04.6 LTS" ;; *) echo 29.10.1 ;; esac'
  step_docker
  [ "$(status_of docker)" = ok ]
  [ "$(status_of "docker engine")" = warning ]
  [ "$(failure_count)" -eq 0 ]
}

@test "--install-docker-engine refuses when Docker Desktop is installed" {
  WSL=2 ASSUME_YES=1 DOCKER_REPO_OS=ubuntu DOCKER_CODENAME=noble
  touch "$ATHENA_DOCKER_DESKTOP_EXE"
  as_root() { echo "as_root must not run" >&2; return 1; }
  run install_docker_engine
  [ "$status" -eq 1 ]
  [[ "$output" == *"WSL integration"* && "$output" != *"as_root must not run"* ]]
}

@test "a Docker too old for BuildKit secrets fails" {
  make_stub docker 'echo 20.10.24'
  step_docker || true
  [ "$(status_of docker)" = failed ]
  [[ "$(detail_of docker)" == *"too old"* ]]
}

@test "--skip-docker skips the check without counting as a failure" {
  SKIP_DOCKER=1
  step_docker
  [ "$(status_of docker)" = skipped ]
  [ "$(failure_count)" -eq 0 ]
}

# --- Project dependencies and the whole run -------------------------------------

@test "npm ci runs only when the lock file changed" {
  d="$TMP/app"
  mkdir -p "$d/node_modules"
  echo '{}' >"$d/package-lock.json"
  npm_install_needed "$d"
  touch -t 202001010000 "$d/package-lock.json"
  echo '{}' >"$d/node_modules/.package-lock.json"
  run ! npm_install_needed "$d"
}

@test "project deps report a missing uv or npm instead of crashing" {
  REPO_ROOT="$TMP"
  have() { [ "$1" != uv ] && [ "$1" != npm ] && command -v "$1" >/dev/null 2>&1; }
  step_project_deps
  [ "$(status_of "backend deps")" = failed ]
  [ "$(status_of "frontend deps")" = failed ]
  [[ "$(detail_of "python 3.14")" == *"uv is not available"* ]]
}

@test "unknown options are a usage error" {
  run parse_args --bogus
  [ "$status" -eq 2 ]
  [[ "$output" == *"unknown option: --bogus"* ]]
  run parse_args --prefix
  [ "$status" -eq 2 ]
}

@test "--help prints usage and exits 0" {
  run bash "$SCRIPT" --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"Usage: scripts/setup-dev.sh"* ]]
}

@test "a relative --prefix is made absolute" {
  (
    cd "$TMP"
    parse_args --prefix tools
    [ "$PREFIX" = "$TMP/tools" ]
  )
}

@test "a full dry run changes nothing and exits 0 when all is present" {
  ubuntu_release
  echo "Linux version 6.8.0-45-generic" >"$ATHENA_PROC_VERSION_FILE"
  for t in kind kubectl uv node age; do
    v="$(pinned_version "$t")"
    make_stub "$t" "echo 'v$v'"
  done
  make_stub docker 'echo 29.1.2'
  make_stub dpkg-query 'echo "install ok installed"'
  make_stub make 'echo "GNU Make 4.3"'
  run bash "$SCRIPT" --dry-run --prefix "$TMP/fresh" --skip-project-deps --no-update-check
  [ "$status" -eq 0 ]
  [[ "$output" == *"dry run"* ]]
  [ ! -e "$TMP/fresh" ]
  [ ! -e "$HOME/.bashrc" ]
}

@test "the whole run exits 1 and summarises when something is missing" {
  ubuntu_release
  echo "Linux version 6.8.0-45-generic" >"$ATHENA_PROC_VERSION_FILE"
  for t in kind kubectl uv node age; do make_stub "$t" "echo 'v$(pinned_version "$t")'"; done
  make_stub docker 'echo "Cannot connect to the Docker daemon" >&2; exit 1'
  make_stub dpkg-query 'echo "install ok installed"'
  make_stub make 'echo "GNU Make 4.3"'
  run bash "$SCRIPT" --prefix "$TMP/fresh" --no-modify-path --skip-project-deps --no-update-check
  [ "$status" -eq 1 ]
  [[ "$output" == *"COMPONENT"* && "$output" == *"1 item(s) need attention"* ]]
}
