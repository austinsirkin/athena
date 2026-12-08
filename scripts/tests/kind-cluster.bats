#!/usr/bin/env bats
# Tests for scripts/kind-cluster.sh, with docker and kind replaced by stubs.
# shellcheck disable=SC2016,SC2030,SC2031,SC2329

bats_require_minimum_version 1.5.0

SCRIPT="$BATS_TEST_DIRNAME/../kind-cluster.sh"

setup() {
  TMP="$(mktemp -d)"
  STUB="$TMP/stub"
  mkdir -p "$STUB" "$TMP/inotify"
  PATH="$STUB:$PATH"
  export ATHENA_PROC_VERSION_FILE="$TMP/proc-version"
  export ATHENA_INOTIFY_DIR="$TMP/inotify"
  export ATHENA_REPO_ROOT="$TMP/home/athena"
  export KIND_LOG_DIR="$TMP/logs"
  echo "Linux version 6.8.0-45-generic" >"$ATHENA_PROC_VERSION_FILE"
  echo 8192 >"$TMP/inotify/max_user_instances"
  echo 1048576 >"$TMP/inotify/max_user_watches"
  export CGROUP=2 MEM=8589934592
  healthy_docker
  # shellcheck source=../kind-cluster.sh
  source "$SCRIPT"
  check_port() { ok "127.0.0.1:443 is free"; }
}

teardown() {
  rm -rf "$TMP"
}

make_stub() {
  printf '#!/usr/bin/env bash\n%s\n' "$2" >"$STUB/$1"
  chmod +x "$STUB/$1"
}

healthy_docker() {
  make_stub docker 'case "$*" in
    *CgroupVersion*) echo "$CGROUP" ;;
    *MemTotal*) echo "$MEM" ;;
    *ServerVersion*) echo 29.1.2 ;;
    "inspect "*) exit "${NODE_MISSING:-0}" ;;
    *"crictl ps -a --name"*) echo "c0ffee" ;;
    *"crictl ps -a"*) echo "CONTAINER  NAME            STATE"; echo "c0ffee     kube-apiserver  Exited" ;;
    *"crictl logs"*) echo "E1208 failed to read encryption provider config: open /etc/kubernetes/encryption/encryption-config.yaml: no such file" ;;
    *journalctl*) echo "kubelet: Started kubelet" ;;
  esac'
}

@test "a healthy machine passes the preflight" {
  run preflight
  [ "$status" -eq 0 ]
  [[ "$output" == *"Docker 29.1.2 is running"* && "$output" == *"cgroup v2"* ]]
}

@test "cgroup v1 on WSL is a problem with the .wslconfig fix" {
  echo "Linux version 6.6.87.2-microsoft-standard-WSL2" >"$ATHENA_PROC_VERSION_FILE"
  CGROUP=1
  run preflight
  [ "$status" -eq 1 ]
  [[ "$output" == *"cgroup v1"* && "$output" == *"kernelCommandLine = cgroup_no_v1=all"* && "$output" == *"systemd=true"* ]]
}

@test "cgroup v1 on plain Linux names the kernel option" {
  CGROUP=1
  run preflight
  [ "$status" -eq 1 ]
  [[ "$output" == *"systemd.unified_cgroup_hierarchy=1"* ]]
}

@test "the repository on a Windows drive under WSL stops the preflight" {
  echo "Linux version 6.6.87.2-microsoft-standard-WSL2" >"$ATHENA_PROC_VERSION_FILE"
  REPO_ROOT=/mnt/c/users/me/repos/athena
  run preflight
  [ "$status" -eq 1 ]
  [[ "$output" == *"Windows drive"* && "$output" == *"git clone"* ]]
}

@test "ATHENA_ALLOW_WINDOWS_DRIVE=1 turns that into a warning" {
  echo "Linux version 6.6.87.2-microsoft-standard-WSL2" >"$ATHENA_PROC_VERSION_FILE"
  REPO_ROOT=/mnt/c/users/me/repos/athena
  ATHENA_ALLOW_WINDOWS_DRIVE=1 run preflight
  [ "$status" -eq 0 ]
  [[ "$output" == *"warning"*"Windows drive"* ]]
}

@test "the same path outside WSL is fine" {
  REPO_ROOT=/mnt/c/data/athena
  run preflight
  [ "$status" -eq 0 ]
}

@test "Docker not running stops the preflight without further Docker checks" {
  make_stub docker 'echo "Cannot connect to the Docker daemon" >&2; exit 1'
  run preflight
  [ "$status" -eq 1 ]
  [[ "$output" == *"Docker isn't running"* && "$output" != *"cgroup"* ]]
}

@test "low inotify limits and little memory are warnings, not failures" {
  echo 128 >"$TMP/inotify/max_user_instances"
  MEM=2147483648
  run preflight
  [ "$status" -eq 0 ]
  [[ "$output" == *"inotify limits are low"* && "$output" == *"sysctl fs.inotify.max_user_instances=512"* ]]
  [[ "$output" == *"2048 MiB"* ]]
}

@test "a failed create shows the API server's own error, saves logs and cleans up" {
  make_stub kind 'echo "$*" >>"'"$TMP"'/kind-calls"; case "$1" in create) exit 1 ;; export) mkdir -p "$3" ;; esac'
  run create "$TMP/cluster.yaml" --wait 180s
  [ "$status" -eq 1 ]
  [[ "$output" == *"failed to read encryption provider config"* ]]
  [[ "$output" == *"Full logs saved in $TMP/logs"* && "$output" == *"half-created cluster was removed"* ]]
  grep -q -- "create cluster --name athena --config $TMP/cluster.yaml --retain --wait 180s" "$TMP/kind-calls"
  grep -q "^delete cluster --name athena" "$TMP/kind-calls"
}

@test "a node that never started is reported as such" {
  make_stub kind 'case "$1" in create) exit 1 ;; esac'
  NODE_MISSING=1 run create "$TMP/cluster.yaml"
  [ "$status" -eq 1 ]
  [[ "$output" == *"does not exist"* ]]
}

@test "a successful create leaves the cluster alone" {
  make_stub kind 'echo "$*" >>"'"$TMP"'/kind-calls"'
  run create "$TMP/cluster.yaml"
  [ "$status" -eq 0 ]
  run ! grep -q delete "$TMP/kind-calls"
}

@test "usage errors exit 2" {
  run main
  [ "$status" -eq 2 ]
  run main create
  [ "$status" -eq 2 ]
}
