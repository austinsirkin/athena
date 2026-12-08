# shellcheck shell=bash
# What to tell the user about their Docker, shared by setup-dev.sh and
# kind-cluster.sh. Written for bash 3.2 (macOS) too.
#
# On WSL2 the 'docker' command can talk to Docker Desktop (through its WSL
# integration) or to a Docker Engine installed inside the distro. Both work,
# but when both exist the local engine usually wins the socket, and the fixes
# differ, so every hint first says which one answered.

DOCKER_DESKTOP_EXE="${ATHENA_DOCKER_DESKTOP_EXE:-/mnt/c/Program Files/Docker/Docker/Docker Desktop.exe}"

# "Docker Desktop" when Docker Desktop's engine answered; otherwise the OS of
# the machine the engine runs on (for a local engine in WSL: "Ubuntu ...").
docker_operating_system() {
  docker info --format '{{.OperatingSystem}}' 2>/dev/null || true
}

docker_is_desktop() {
  case "$(docker_operating_system)" in
    *"Docker Desktop"*) return 0 ;;
  esac
  return 1
}

docker_desktop_installed() { [[ -e "$DOCKER_DESKTOP_EXE" ]]; }

# Steps to stop a Docker Engine installed inside WSL and use Docker Desktop.
local_engine_switch_steps() {
  echo "stop the engine inside Ubuntu and switch to Docker Desktop: 'sudo service docker stop' (with systemd: 'sudo systemctl disable --now docker docker.socket'), optionally remove it with 'sudo apt-get remove docker-ce docker-ce-cli containerd.io docker.io', run 'unset DOCKER_HOST; docker context use default', turn on Docker Desktop > Settings > Resources > WSL integration for this distro, then open a new terminal. 'docker info --format {{.OperatingSystem}}' should then say Docker Desktop"
}

# cgroup_v1_fix WSL(0|2): how to get cgroup v2, for whichever Docker answered.
cgroup_v1_fix() {
  local wsl="$1"
  if [[ "$wsl" -ne 2 ]]; then
    echo "Boot with the kernel option systemd.unified_cgroup_hierarchy=1 (or cgroup_no_v1=all) to switch to cgroup v2."
  elif docker_is_desktop; then
    echo "This is Docker Desktop running on a WSL kernel that still mounts cgroup v1. In Windows, add '[wsl2]' and 'kernelCommandLine = cgroup_no_v1=all' to %UserProfile%\\.wslconfig, quit Docker Desktop, run 'wsl --shutdown' in PowerShell, start Docker Desktop again (and update it if it is old)."
  elif docker_desktop_installed; then
    echo "The 'docker' command is talking to a Docker Engine installed inside this WSL distro, not to Docker Desktop. Either $(local_engine_switch_steps); or keep the local engine and switch WSL to cgroup v2: add '[wsl2]' and 'kernelCommandLine = cgroup_no_v1=all' to %UserProfile%\\.wslconfig, add '[boot]' and 'systemd=true' to /etc/wsl.conf, run 'wsl --shutdown' in PowerShell and reopen Ubuntu."
  else
    echo "On WSL2: add '[wsl2]' and 'kernelCommandLine = cgroup_no_v1=all' to %UserProfile%\\.wslconfig in Windows, add '[boot]' and 'systemd=true' to /etc/wsl.conf, run 'wsl --shutdown' in PowerShell and reopen Ubuntu (or use Docker Desktop for Windows with WSL integration)."
  fi
}

# Non-empty when, on WSL, a local engine answers although Docker Desktop is
# installed: worth a warning even when it works.
local_engine_shadowing_desktop() {
  local wsl="$1"
  [[ "$wsl" -eq 2 ]] || return 0
  docker_desktop_installed || return 0
  docker_is_desktop && return 0
  echo "Docker Desktop is installed, but 'docker' is talking to a separate Docker Engine inside this WSL distro ($(docker_operating_system)). To use Docker Desktop instead, $(local_engine_switch_steps)."
}
