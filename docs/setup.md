# Setting up Athena

The detail behind the README's quick start: the quick run without Kubernetes, what the setup script installs, the checks `make up` runs, and how to work on the code without the cluster.

## Quick run without Kubernetes

To try the app with nothing but Docker (Compose v2) and `make`:

```bash
make local-up      # build athena_app, start it with PostgreSQL: http://127.0.0.1:8000
                   # sign up (the first account is the Admin), then:
make local-demo    # add "Demo: Pharmacogenomics" with cases at every review step
make local-down    # stop (data kept); make local-reset deletes the data
```

`compose.yaml` runs the same `athena_app` image with Django's development
settings and development-only keys, over plain HTTP, against the same
PostgreSQL release without TLS. Port 8000 is published on 127.0.0.1 only and
the database has no published port. It is for trying the app and for demos;
`make up` is the production-like setup (HTTPS, mutual TLS to the database,
Kubernetes). The browser suite runs against it too:
`make local-reset local-up e2e-browser E2E_BASE=http://127.0.0.1:8000`.

## Prerequisites

- Docker 23 or newer (BuildKit is the default)
- [kind](https://kind.sigs.k8s.io/) 0.24 or newer, and `kubectl`
- [uv](https://docs.astral.sh/uv/) (it also installs Python 3.14)
- Node.js 24
- [age](https://age-encryption.org/) for decrypting backups
- GNU `make` 3.82 or newer, `git`, `openssl`, `curl`

Nothing calls a cloud service. Everything runs on your machine.

### Installing them with one script

```bash
scripts/setup-dev.sh            # or: make setup
```

It works on Ubuntu and Debian, on Windows through WSL2 (Ubuntu), and on macOS,
on Intel/AMD and ARM machines. It:

1. Detects the system and refuses clearly where it can't help: WSL1 (it says
   how to convert to WSL2), Git Bash or Cygwin on Windows (it says how to
   install WSL2), or an unsupported CPU.
2. Installs missing system packages: on Ubuntu/Debian with `apt` (`make curl
   git openssl ca-certificates tar xz-utils`, asks before using `sudo`); on
   macOS with Homebrew (`bash make openssl@3`, because macOS ships bash 3.2
   and make 3.81, which are too old for the scripts and the Makefile).
3. Installs pinned versions of kind, kubectl, uv, Node.js and age into
   `~/.local/bin` (no `sudo`). Every download is checked against a SHA-256
   recorded in the script; on a mismatch nothing is installed. A tool already
   on your `PATH` at a version this project supports is left as it is.
4. Adds `~/.local/bin` (and on macOS the Homebrew tools) to your `PATH` in
   your shell's start-up file, inside a marked block it updates in place.
5. Checks Docker is installed and running and says exactly what to do if not.
   On WSL2 that is usually: Docker Desktop for Windows with *Settings >
   Resources > WSL integration* turned on for your distro. To use Docker
   Engine inside WSL2 or on Linux instead, add `--install-docker-engine` (it
   uses Docker's apt repository and checks its signing key fingerprint).
   WSL2 distros often run without systemd, so `systemctl` can't start Docker
   there; the script notices and suggests `sudo service docker start`, or
   turning systemd on (`[boot]` `systemd=true` in `/etc/wsl.conf`, then
   `wsl --shutdown` in PowerShell).
6. Installs Python 3.14 with uv and the project's Python and npm
   dependencies from their lock files.

It ends with a table of what was already there, what it installed and what
still needs you, and exits non-zero if anything is missing. Running it again
is safe: finished steps are skipped.

| Option | Effect |
|---|---|
| `--dry-run` | Show what would be installed; change nothing |
| `--yes` | Don't ask before installing system packages |
| `--prefix DIR` | Install the tools into `DIR/bin` instead of `~/.local/bin` |
| `--install-docker-engine` | Install Docker Engine on Ubuntu/Debian/WSL2 if Docker is missing |
| `--skip-docker` | Don't check Docker |
| `--skip-project-deps` | Don't install Python 3.14 or the project dependencies |
| `--no-modify-path` | Leave your shell start-up files alone |
| `--force` | Install the pinned versions even if suitable ones are already installed |

On WSL2, the repository must live inside Linux (for example `~/athena`), not
under `/mnt/c`: Windows drives are slow from WSL, Docker mounts from there are
unreliable, and they can't keep the generated secret files private. Both
`make setup` and `make up` refuse to run from there; `scripts/move-to-wsl.sh`
(or `make move-to-wsl`) copies the repository to `~/athena` on the same branch
without needing a GitHub sign-in, and `make setup` offers to run it for you.
Both also warn when the checkout is behind GitHub, so fixes aren't missed.

The Docker check says which Docker answered. On WSL2 that's either Docker
Desktop or a Docker Engine installed inside the distro. Each gets its own fix:
for cgroup v1 under Docker Desktop, the `.wslconfig` kernel option and
`wsl --shutdown`; for a local engine that hides Docker Desktop, how to stop it
and switch back. `--install-docker-engine` refuses when Docker Desktop is
installed.

To upgrade a tool, change its version at the top of `scripts/setup-dev.sh`
and replace its four checksums with the ones from that release's checksum
file. The tests fail if any platform is missing a checksum or two share one.

## What `make up` does

```bash
make up      # create the kind cluster, build both images, load them, deploy
make smoke   # check https://127.0.0.1, database isolation and encryption
```

`make up` generates random secrets, a private certificate authority with the
TLS certificates, and the etcd encryption key the first time (see
[Configuration](operations.md#configuration) and [Encryption](security.md#encryption)), runs the
migration Job, and waits until the app is ready. Open <https://127.0.0.1/>.

The app only speaks HTTPS. To avoid the browser warning, trust the local CA
at `infra/k8s/overlays/local/.secrets/tls/ca.crt` (on macOS:
`sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain <ca.crt>`;
on Linux: copy it to `/usr/local/share/ca-certificates/athena.crt` and run
`sudo update-ca-certificates`).

Before creating the cluster, `make up` checks that this machine can run it
(`make preflight` runs only the checks): Docker is running, uses cgroup v2
(current Kubernetes refuses cgroup v1) and has at least 4 GiB of memory and 2
CPUs, and on WSL2 the repository is not on the Windows drive. It warns about
low inotify limits, something already on port 443, or a checkout behind
GitHub. If creating the cluster
still fails, it hides kubeadm's stack trace and says in plain words what
went wrong and what to do (the encryption key can't be read, too many open
files, out of memory or disk, etcd too slow, the API server can't reach etcd,
the kubelet never started it), followed by the error lines that show it. The
full logs go to `.kind-logs/`, and the half-created cluster is removed so
`make up` can simply be run again. It then starts kind's plain default
cluster for a moment: if that works, the problem is in Athena's settings; if
it fails too, Docker on this machine can't run Kubernetes yet.

Port 443 on 127.0.0.1 must be free. To use another port, change `hostPort` in
`infra/kind/cluster.yaml` before creating the cluster.

## Developing without the cluster

- **UI only, no backend:** `cd frontend && npm ci && npm run dev:mock` runs the
  UI with an in-memory API and demo accounts (see
  [docs/frontend.md](frontend.md#running-it)).
- **UI against a Django dev server:** `npm run dev` proxies `/api` to
  `127.0.0.1:8000`. The backend needs PostgreSQL over mutual TLS even in
  development; the quickest way to get one is the `athena_db` image with
  certificates from `scripts/gen-certs.sh`, as `scripts/test-backend.sh` does.
- **Backend tests** always run against a real `athena_db` container:
  `make test-backend`. Extra pytest arguments pass through, for example
  `scripts/test-backend.sh -k cases`.
