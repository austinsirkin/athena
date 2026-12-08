#!/usr/bin/env bash
# Create the local kind cluster, checking first that this machine can run it
# and, if creation fails anyway, showing why instead of a kubeadm stack trace.
#
#   scripts/kind-cluster.sh preflight
#   scripts/kind-cluster.sh create CONFIG [kind create cluster options...]
#
# `make cluster-up` runs preflight before it writes any key, then create.
#
# Environment: CLUSTER (default athena), KIND_LOG_DIR (default
# .kind-logs/<time>), ATHENA_ALLOW_WINDOWS_DRIVE=1 to skip the /mnt/<drive>
# check on WSL (not recommended: secret files can't be private there).

CLUSTER="${CLUSTER:-athena}"
NODE="${CLUSTER}-control-plane"
PROC_VERSION_FILE="${ATHENA_PROC_VERSION_FILE:-/proc/version}"
INOTIFY_DIR="${ATHENA_INOTIFY_DIR:-/proc/sys/fs/inotify}"
REPO_ROOT="${ATHENA_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
MIN_MEMORY_BYTES=$((4 * 1024 * 1024 * 1024))
MIN_INOTIFY_INSTANCES=512
MIN_INOTIFY_WATCHES=524288

PROBLEMS=0

ok() { printf '  ok       %s\n' "$*"; }
note() { printf '  warning  %s\n' "$*" >&2; }
problem() {
  printf '  PROBLEM  %s\n' "$*" >&2
  PROBLEMS=$((PROBLEMS + 1))
}

is_wsl() { [[ -r "$PROC_VERSION_FILE" ]] && grep -qi microsoft "$PROC_VERSION_FILE"; }

check_docker() {
  local out
  if ! command -v docker >/dev/null 2>&1; then
    problem "docker is not installed (run scripts/setup-dev.sh)"
    return 1
  fi
  if ! out="$(docker info --format '{{.ServerVersion}}' 2>&1)"; then
    out="$(printf '%s' "$out" | tr -s '\n' ' ' | sed 's/^ *//; s/ *$//')"
    problem "Docker isn't running or you can't reach it: $out (scripts/setup-dev.sh says how to fix it)"
    return 1
  fi
  ok "Docker $out is running"
}

# Kubernetes 1.35+ refuses to run on cgroup v1, and the node image kind uses is
# newer, so the kubelet in the node would never start.
check_cgroup() {
  local version
  version="$(docker info --format '{{.CgroupVersion}}' 2>/dev/null || true)"
  case "$version" in
    2) ok "Docker uses cgroup v2" ;;
    1)
      if is_wsl; then
        problem "Docker uses cgroup v1, which current Kubernetes refuses to run on. On WSL2: in Windows, add these two lines to %UserProfile%\\.wslconfig: '[wsl2]' and 'kernelCommandLine = cgroup_no_v1=all'; in Ubuntu, add '[boot]' and 'systemd=true' to /etc/wsl.conf; then run 'wsl --shutdown' in PowerShell and reopen Ubuntu. Docker Desktop with WSL integration also works, as it uses cgroup v2."
      else
        problem "Docker uses cgroup v1, which current Kubernetes refuses to run on. Boot with the kernel option systemd.unified_cgroup_hierarchy=1 (or cgroup_no_v1=all) to switch to cgroup v2."
      fi
      ;;
    *) note "could not tell Docker's cgroup version ('$version'); cgroup v2 is required" ;;
  esac
}

check_repo_location() {
  is_wsl || return 0
  case "$REPO_ROOT" in
    /mnt/[a-zA-Z]/*)
      if [[ "${ATHENA_ALLOW_WINDOWS_DRIVE:-0}" == "1" ]]; then
        note "repository is on the Windows drive ($REPO_ROOT); continuing because ATHENA_ALLOW_WINDOWS_DRIVE=1"
      else
        problem "the repository is on the Windows drive ($REPO_ROOT). The cluster's encryption key and the app's secrets are generated here, and on /mnt/<drive> 'chmod 600' has no effect, so they would be readable by anything on Windows; bind mounts from there into the cluster are also slow and unreliable. Clone it inside WSL instead: cd ~ && git clone https://github.com/austinsirkin/athena.git"
      fi
      ;;
  esac
}

# kind's known issue: too few inotify instances make pods fail with
# "too many open files" (https://kind.sigs.k8s.io/docs/user/known-issues/).
check_inotify() {
  local instances watches
  [[ -r "$INOTIFY_DIR/max_user_instances" ]] || return 0
  instances="$(cat "$INOTIFY_DIR/max_user_instances")"
  watches="$(cat "$INOTIFY_DIR/max_user_watches")"
  if ((instances < MIN_INOTIFY_INSTANCES || watches < MIN_INOTIFY_WATCHES)); then
    note "inotify limits are low (instances $instances, watches $watches); pods may fail with 'too many open files'. Raise them: sudo sysctl fs.inotify.max_user_instances=$MIN_INOTIFY_INSTANCES fs.inotify.max_user_watches=$MIN_INOTIFY_WATCHES"
  else
    ok "inotify limits (instances $instances, watches $watches)"
  fi
}

check_memory() {
  local bytes
  bytes="$(docker info --format '{{.MemTotal}}' 2>/dev/null || true)"
  [[ "$bytes" =~ ^[0-9]+$ ]] || return 0
  if ((bytes < MIN_MEMORY_BYTES)); then
    note "Docker has $((bytes / 1024 / 1024)) MiB of memory; 4 GiB or more is recommended (Docker Desktop: Settings > Resources; WSL: 'memory=' in .wslconfig)"
  else
    ok "Docker has $((bytes / 1024 / 1024)) MiB of memory"
  fi
}

check_port() {
  if (exec 3<>/dev/tcp/127.0.0.1/443) 2>/dev/null; then
    note "something is already listening on 127.0.0.1:443; the cluster can't publish the app there (change hostPort in infra/kind/cluster.yaml, or stop that program)"
  else
    ok "127.0.0.1:443 is free"
  fi
}

preflight() {
  echo "Checking this machine can run the kind cluster:"
  if check_docker; then
    check_cgroup
    check_memory
  fi
  check_repo_location
  check_inotify
  check_port
  if ((PROBLEMS > 0)); then
    echo "kind-cluster: $PROBLEMS problem(s) above must be fixed before the cluster can start." >&2
    return 1
  fi
}

# Print the tail of a control-plane container's log from inside the node.
component_log() {
  local name="$1" id
  id="$(docker exec "$NODE" crictl ps -a --name "$name" -q 2>/dev/null | head -n 1)" || true
  if [[ -z "$id" ]]; then
    echo "  ($name never started)"
    return 0
  fi
  docker exec "$NODE" crictl logs --tail 25 "$id" 2>&1 | sed 's/^/  /'
}

diagnose() {
  local log_dir="$1"
  echo >&2
  echo "kind-cluster: creating the cluster failed. What the node reports:" >&2
  if ! docker inspect "$NODE" >/dev/null 2>&1; then
    echo "  the node container $NODE does not exist (Docker could not start it)" >&2
    return 0
  fi
  {
    echo "--- containers in the node"
    docker exec "$NODE" crictl ps -a 2>&1 | sed 's/^/  /'
    echo "--- kube-apiserver (last lines)"
    component_log kube-apiserver
    echo "--- etcd (last lines)"
    component_log etcd
    echo "--- kubelet (last lines)"
    docker exec "$NODE" journalctl -u kubelet --no-pager -n 25 2>&1 | sed 's/^/  /'
  } >&2
  if kind export logs "$log_dir" --name "$CLUSTER" >/dev/null 2>&1; then
    echo "Full logs saved in $log_dir (attach them when asking for help)." >&2
  fi
}

create() {
  local config="$1" log_dir
  shift
  log_dir="${KIND_LOG_DIR:-$REPO_ROOT/.kind-logs/$(date +%Y%m%d-%H%M%S)}"
  # --retain keeps the node after a failure so its logs can be read.
  if kind create cluster --name "$CLUSTER" --config "$config" --retain "$@"; then
    return 0
  fi
  diagnose "$log_dir"
  kind delete cluster --name "$CLUSTER" >/dev/null 2>&1 || true
  echo "kind-cluster: the half-created cluster was removed; fix the cause above and run 'make up' again." >&2
  return 1
}

main() {
  case "${1:-}" in
    preflight) preflight ;;
    create)
      [[ $# -ge 2 ]] || {
        echo "usage: $0 create CONFIG [kind options...]" >&2
        return 2
      }
      shift
      create "$@"
      ;;
    *)
      echo "usage: $0 preflight | create CONFIG [kind options...]" >&2
      return 2
      ;;
  esac
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  set -Eeuo pipefail
  main "$@"
fi
