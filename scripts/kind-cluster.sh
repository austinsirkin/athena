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

# Last lines of a control-plane container's log inside the node; empty if the
# container was never created.
component_log() {
  local name="$1" id
  id="$(docker exec "$NODE" crictl ps -a --name "$name" -q 2>/dev/null | head -n 1)" || true
  [[ -n "$id" ]] || return 0
  docker exec "$NODE" crictl logs --tail 40 "$id" 2>&1 || true
}

# How the container last ended, for example "Exited 137" (137 = killed,
# usually for lack of memory). Empty if unknown.
component_exit() {
  local name="$1" id
  id="$(docker exec "$NODE" crictl ps -a --name "$name" -q 2>/dev/null | head -n 1)" || true
  [[ -n "$id" ]] || return 0
  docker exec "$NODE" crictl inspect --output go-template \
    --template '{{.status.state}} {{.status.exitCode}} {{.status.reason}}' "$id" 2>/dev/null || true
}

# explain_failure APISERVER_LOG ETCD_LOG KUBELET_LOG APISERVER_EXIT ETCD_EXIT
# Prints one plain-English cause and what to do, from the first pattern that
# matches. Order matters: the most specific causes come first.
explain_failure() {
  local api="$1" etcd="$2" kubelet="$3" api_exit="$4" etcd_exit="$5" all
  all="$api"$'\n'"$etcd"$'\n'"$kubelet"
  case "$all" in
    *"encryption provider config"* | *"encryption-config.yaml"*"no such file"* | *"encryption-config.yaml"*"permission denied"*)
      echo "CAUSE: the API server can't read the etcd encryption key that is mounted from $REPO_ROOT/infra/kind/.secrets."
      echo "NEXT:  on WSL, clone the repository inside Linux (not under /mnt/c) and run 'make up' there; with Docker Desktop also check Settings > Resources > File sharing / WSL integration."
      return
      ;;
    *"too many open files"* | *"failed to create fsnotify watcher"*)
      echo "CAUSE: the node ran out of inotify instances ('too many open files')."
      echo "NEXT:  sudo sysctl fs.inotify.max_user_instances=512 fs.inotify.max_user_watches=524288, then 'make up'."
      return
      ;;
    *"cgroup v1"* | *"cgroupv1"* | *"failCgroupV1"*)
      echo "CAUSE: the kubelet refuses to run because Docker uses cgroup v1."
      echo "NEXT:  'make preflight' prints the fix for this machine."
      return
      ;;
    *"no space left on device"* | *"DiskPressure"*)
      echo "CAUSE: Docker is out of disk space."
      echo "NEXT:  free space with 'docker system prune' (and 'docker builder prune'), or give Docker Desktop a bigger disk, then 'make up'."
      return
      ;;
  esac
  case "$api_exit $etcd_exit" in
    *" 137 "* | *OOMKilled*)
      echo "CAUSE: the API server or etcd was killed for lack of memory."
      echo "NEXT:  give Docker at least 4 GiB (Docker Desktop: Settings > Resources > Memory; WSL engine: 'memory=6GB' under [wsl2] in %UserProfile%\\.wslconfig, then 'wsl --shutdown') and run 'make up'."
      return
      ;;
  esac
  case "$etcd" in
    *"took too long"* | *"slow fdatasync"* | *"leader failed to send out heartbeat on time"*)
      echo "CAUSE: etcd (the cluster's database) is too slow to keep up, so the API server keeps timing out. The disk or CPU given to Docker is too slow or too busy."
      echo "NEXT:  close other heavy programs, give Docker more CPU and memory, keep the repository inside WSL (not /mnt/c), and run 'make up' again."
      return
      ;;
  esac
  case "$api" in
    *"2379"*"connection refused"* | *"connection refused"*"2379"* | *"2379"*"context deadline exceeded"* | *"etcd"*"connection refused"*)
      echo "CAUSE: the API server can't reach etcd, so it stops answering."
      echo "NEXT:  see the etcd lines below for why etcd stopped; 'make preflight' checks memory and limits."
      return
      ;;
  esac
  if [[ -z "$api" && -z "$api_exit" ]]; then
    echo "CAUSE: the kubelet never started the API server."
    echo "NEXT:  the kubelet lines below say why; 'make preflight' checks the usual reasons (cgroup v2, limits, memory)."
    return
  fi
  echo "CAUSE: the API server started but stopped answering (state: ${api_exit:-unknown}); none of the known causes matched."
  echo "NEXT:  the last lines below are the API server's own words. Try 'kind create cluster --name probe' (kind's defaults, nothing of ours) to tell whether kind runs on this machine at all, then 'kind delete cluster --name probe'."
}

# Error and warning lines only (klog E/W/F prefixes or common words), last N.
important_lines() {
  local lines
  lines="$(grep -E '^[EWF][0-9]{4} |error|Error|fatal|panic|refused|took too long|killed' | tail -n "${2:-8}")" || true
  if [[ -n "$lines" ]]; then
    printf '%s\n' "$lines" | sed 's/^/    /'
  else
    echo "    (no error lines)"
  fi
}

diagnose() {
  local log_dir="$1" api etcd kubelet api_exit etcd_exit
  echo >&2
  echo "kind-cluster: the Kubernetes control plane didn't come up." >&2
  if ! docker inspect "$NODE" >/dev/null 2>&1; then
    echo "CAUSE: the node container $NODE does not exist, so Docker couldn't start it." >&2
    echo "NEXT:  the lines above from kind say why; check 'docker info' works and Docker has free disk space." >&2
    return 0
  fi
  api="$(component_log kube-apiserver)"
  etcd="$(component_log etcd)"
  kubelet="$(docker exec "$NODE" journalctl -u kubelet --no-pager -n 60 2>&1 || true)"
  api_exit="$(component_exit kube-apiserver)"
  etcd_exit="$(component_exit etcd)"
  {
    explain_failure "$api" "$etcd" "$kubelet" "$api_exit" "$etcd_exit"
    echo
    echo "Evidence (last error lines):"
    echo "  kube-apiserver (${api_exit:-never started}):"
    printf '%s\n' "$api" | important_lines - 8
    echo "  etcd (${etcd_exit:-never started}):"
    printf '%s\n' "$etcd" | important_lines - 6
    echo "  kubelet:"
    printf '%s\n' "$kubelet" | important_lines - 6
  } >&2
  mkdir -p "$log_dir"
  if kind export logs "$log_dir" --name "$CLUSTER" >/dev/null 2>&1; then
    echo "Full logs: $log_dir (attach them when asking for help)." >&2
  fi
}

# kind prints kubeadm's whole verbose output and a Go stack trace on failure.
# Keep all of it in a file and show only kind's own progress lines.
create() {
  local config="$1" log_dir rc
  shift
  log_dir="${KIND_LOG_DIR:-$REPO_ROOT/.kind-logs/$(date +%Y%m%d-%H%M%S)}"
  mkdir -p "$log_dir"
  # --retain keeps the node after a failure so its logs can be read.
  set +e
  kind create cluster --name "$CLUSTER" --config "$config" --retain "$@" 2>&1 |
    tee "$log_dir/kind-create.log" | progress_lines
  rc="${PIPESTATUS[0]}"
  set -e
  if [[ "$rc" -eq 0 ]]; then
    rm -rf "$log_dir"
    rmdir "$(dirname "$log_dir")" 2>/dev/null || true
    return 0
  fi
  diagnose "$log_dir"
  kind delete cluster --name "$CLUSTER" >/dev/null 2>&1 || true
  echo "kind-cluster: the half-created cluster was removed. Fix the cause above, then run 'make up' again. (kind's full output: $log_dir/kind-create.log)" >&2
  return 1
}

# kind's progress (" ✓ Preparing nodes", "Creating cluster ...") without the
# kubeadm log lines and stack frames.
progress_lines() {
  grep --line-buffered -vE '^[IWEF][0-9]{4} |^[[:space:]]+[^[:space:]✓✗•]|^(k8s\.io|github\.com|runtime|main)[./]|^error: |^Command Output:|^Stack Trace:' || true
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
