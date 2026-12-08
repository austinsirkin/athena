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
  export ATHENA_NO_UPDATE_CHECK=1 ATHENA_SKIP_PROBE=1
  export ATHENA_DOCKER_DESKTOP_EXE="$TMP/Docker Desktop.exe"
  echo "Linux version 6.8.0-45-generic" >"$ATHENA_PROC_VERSION_FILE"
  echo 8192 >"$TMP/inotify/max_user_instances"
  echo 1048576 >"$TMP/inotify/max_user_watches"
  export CGROUP=2 MEM=8589934592 CPUS=8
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
    *NCPU*) echo "$CPUS" ;;
    *OperatingSystem*) echo "${DOCKER_OS:-Docker Desktop}" ;;
    *ServerVersion*) echo 29.1.2 ;;
    "inspect "*) exit "${NODE_MISSING:-0}" ;;
    *"--name kube-apiserver"*) [ -n "$API_LOG$API_STATE" ] && echo api ;;
    *"--name etcd"*) [ -n "$ETCD_LOG$ETCD_STATE" ] && echo etcd ;;
    *"crictl inspect"*api) echo "$API_STATE" ;;
    *"crictl inspect"*etcd) echo "$ETCD_STATE" ;;
    *"crictl logs"*api) printf "%b\n" "$API_LOG" ;;
    *"crictl logs"*etcd) printf "%b\n" "$ETCD_LOG" ;;
    *journalctl*) printf "%b\n" "${KUBELET_LOG:-I1208 kubelet started}" ;;
  esac'
  export API_LOG="" ETCD_LOG="" API_STATE="" ETCD_STATE="" KUBELET_LOG=""
}

failing_kind() {
  make_stub kind 'echo "$*" >>"'"$TMP"'/kind-calls"
    case "$1" in
      create)
        case "$*" in *athena-probe*) exit "${PROBE_RC:-0}" ;; esac
        echo "Creating cluster \"athena\" ..."
        echo " ✓ Preparing nodes"
        echo "I1208 04:54:14.138303     228 round_trippers.go:632] \"Response\" verb=\"POST\""
        echo "error: error execution phase wait-control-plane: could not bootstrap the admin user"
        echo "k8s.io/kubernetes/cmd/kubeadm/app/cmd/phases/workflow.(*Runner).Run.func1"
        echo "        k8s.io/kubernetes/cmd/kubeadm/app/cmd/phases/workflow/runner.go:262"
        exit 1 ;;
      export) mkdir -p "$3" ;;
    esac'
}

# diagnose() with the given component logs; prints its explanation.
diagnosis() {
  failing_kind
  run create "$TMP/cluster.yaml"
  [ "$status" -eq 1 ]
}

@test "a healthy machine passes the preflight" {
  run preflight
  [ "$status" -eq 0 ]
  [[ "$output" == *"Docker 29.1.2 is running"* && "$output" == *"cgroup v2"* ]]
}

@test "Docker Desktop on cgroup v1 under WSL gets the .wslconfig fix" {
  echo "Linux version 6.6.87.2-microsoft-standard-WSL2" >"$ATHENA_PROC_VERSION_FILE"
  CGROUP=1
  run preflight
  [ "$status" -eq 1 ]
  [[ "$output" == *"(Docker Desktop) uses cgroup v1"* && "$output" == *"kernelCommandLine = cgroup_no_v1=all"* ]]
  [[ "$output" != *"systemd=true"* ]]
}

@test "a local engine hiding Docker Desktop is a warning" {
  echo "Linux version 6.6.87.2-microsoft-standard-WSL2" >"$ATHENA_PROC_VERSION_FILE"
  touch "$ATHENA_DOCKER_DESKTOP_EXE"
  export DOCKER_OS="Ubuntu 20.04.6 LTS"
  run preflight
  [ "$status" -eq 0 ]
  [[ "$output" == *"talking to a separate Docker Engine"* ]]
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
  [[ "$output" == *"Windows drive"* && "$output" == *"scripts/move-to-wsl.sh"* ]]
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

@test "low inotify limits are a warning with the sysctl fix" {
  echo 128 >"$TMP/inotify/max_user_instances"
  run preflight
  [ "$status" -eq 0 ]
  [[ "$output" == *"inotify limits are low"* && "$output" == *"sysctl fs.inotify.max_user_instances=512"* ]]
}

@test "less than 4 GiB of memory for Docker stops the preflight" {
  MEM=2147483648
  run preflight
  [ "$status" -eq 1 ]
  [[ "$output" == *"only 2048 MiB"* && "$output" == *"Settings > Resources > Memory"* && "$output" == *"memory=6GB"* ]]
}

@test "a single CPU for Docker stops the preflight" {
  CPUS=1
  run preflight
  [ "$status" -eq 1 ]
  [[ "$output" == *"only 1 CPU"* ]]
}

@test "a checkout behind GitHub is a warning that says to git pull" {
  git init -q --bare "$TMP/upstream.git"
  git clone -q "$TMP/upstream.git" "$TMP/work" 2>/dev/null
  git -C "$TMP/work" -c user.name=t -c user.email=t@t commit -q --allow-empty -m one
  git -C "$TMP/work" push -q origin HEAD 2>/dev/null
  git clone -q "$TMP/upstream.git" "$TMP/checkout"
  git -C "$TMP/work" -c user.name=t -c user.email=t@t commit -q --allow-empty -m two
  git -C "$TMP/work" push -q origin HEAD 2>/dev/null
  REPO_ROOT="$TMP/checkout" ATHENA_NO_UPDATE_CHECK=0
  run preflight
  [ "$status" -eq 0 ]
  [[ "$output" == *"1 commit(s) behind GitHub"* && "$output" == *"git pull"* ]]
}

@test "an up-to-date or offline checkout gets no update warning" {
  ATHENA_NO_UPDATE_CHECK=0
  run preflight
  [[ "$output" != *"behind GitHub"* ]]
}

@test "a failed create hides kubeadm's stack trace, saves everything and cleans up" {
  API_STATE="CONTAINER_EXITED 1" API_LOG="E1208 run.go:72] some new failure"
  diagnosis
  [[ "$output" == *"✓ Preparing nodes"* ]]
  [[ "$output" != *"round_trippers"* && "$output" != *"runner.go"* && "$output" != *"error execution phase"* ]]
  grep -q "runner.go:262" "$TMP/logs/kind-create.log"
  [[ "$output" == *"Full logs: $TMP/logs"* && "$output" == *"half-created cluster was removed"* ]]
  grep -q -- "create cluster --name athena --config $TMP/cluster.yaml --retain" "$TMP/kind-calls"
  grep -q "^delete cluster --name athena" "$TMP/kind-calls"
}

@test "unknown failure: shows the API server's own last error and the probe-cluster check" {
  API_STATE="CONTAINER_EXITED 1" API_LOG="I1208 starting\nE1208 run.go:72] some new failure"
  diagnosis
  [[ "$output" == *"CAUSE: the API server started but stopped answering"* ]]
  [[ "$output" == *"some new failure"* && "$output" == *"kind create cluster --name probe"* ]]
}

@test "cause: the encryption key can't be read" {
  API_STATE="CONTAINER_EXITED 1"
  API_LOG="E1208 run.go:72] \"command failed\" err=\"error while parsing file: error reading encryption provider configuration file \\\"/etc/kubernetes/encryption/encryption-config.yaml\\\": open /etc/kubernetes/encryption/encryption-config.yaml: no such file or directory\""
  diagnosis
  [[ "$output" == *"CAUSE: the API server can't read the etcd encryption key"* && "$output" == *"not under /mnt/c"* ]]
}

@test "cause: too many open files" {
  API_STATE="CONTAINER_RUNNING 0" KUBELET_LOG="E1208 kubelet failed to create fsnotify watcher: too many open files"
  diagnosis
  [[ "$output" == *"ran out of inotify instances"* && "$output" == *"sysctl fs.inotify.max_user_instances=512"* ]]
}

@test "cause: the API server was killed for memory" {
  API_STATE="CONTAINER_EXITED 137 OOMKilled" API_LOG="I1208 serving"
  diagnosis
  [[ "$output" == *"killed for lack of memory"* && "$output" == *"Settings > Resources > Memory"* ]]
}

@test "cause: etcd too slow" {
  API_STATE="CONTAINER_EXITED 1" API_LOG="W1208 something"
  ETCD_STATE="CONTAINER_RUNNING 0"
  ETCD_LOG='{"level":"warn","msg":"apply request took too long","took":"2.3s"}'
  diagnosis
  [[ "$output" == *"etcd (the cluster's database) is too slow"* ]]
}

@test "cause: API server can't reach etcd" {
  API_STATE="CONTAINER_EXITED 1"
  API_LOG='W1208 logging.go:55] grpc: addrConn.createTransport failed to connect to {Addr: "127.0.0.1:2379"}: dial tcp 127.0.0.1:2379: connect: connection refused'
  diagnosis
  [[ "$output" == *"can't reach etcd"* ]]
}

@test "cause: out of disk space" {
  API_STATE="CONTAINER_EXITED 1" ETCD_STATE="CONTAINER_EXITED 1" ETCD_LOG="panic: write /var/lib/etcd/member/wal: no space left on device"
  diagnosis
  [[ "$output" == *"out of disk space"* && "$output" == *"docker system prune"* ]]
}

@test "cause: the kubelet never started the API server" {
  KUBELET_LOG="E1208 kubelet.go:1612] Failed to start ContainerManager"
  diagnosis
  [[ "$output" == *"the kubelet never started the API server"* && "$output" == *"Failed to start ContainerManager"* ]]
}

@test "after a failure, a working plain kind cluster points at Athena's settings" {
  API_STATE="CONTAINER_EXITED 1" API_LOG="E1208 x"
  export ATHENA_SKIP_PROBE=0 PROBE_RC=0
  diagnosis
  [[ "$output" == *"kind's default cluster starts fine"* ]]
  grep -q "^create cluster --name athena-probe" "$TMP/kind-calls"
  grep -q "^delete cluster --name athena-probe" "$TMP/kind-calls"
}

@test "after a failure, a failing plain kind cluster points at Docker" {
  API_STATE="CONTAINER_EXITED 1" API_LOG="E1208 x"
  export ATHENA_SKIP_PROBE=0 PROBE_RC=1
  diagnosis
  [[ "$output" == *"kind's own default cluster fails too"* && "$output" == *"Update Docker Desktop"* ]]
  grep -q "^delete cluster --name athena-probe" "$TMP/kind-calls"
}

@test "a node that never started is reported as such" {
  failing_kind
  NODE_MISSING=1 run create "$TMP/cluster.yaml"
  [ "$status" -eq 1 ]
  [[ "$output" == *"does not exist"* ]]
}

@test "a successful create leaves the cluster alone" {
  make_stub kind 'echo "$*" >>"'"$TMP"'/kind-calls"'
  run create "$TMP/cluster.yaml"
  [ "$status" -eq 0 ]
  [ ! -e "$TMP/logs" ]
  run ! grep -q delete "$TMP/kind-calls"
}

@test "usage errors exit 2" {
  run main
  [ "$status" -eq 2 ]
  run main create
  [ "$status" -eq 2 ]
}
