# shellcheck shell=bash
# tls_volume <volume> <uid> <image> <src_dir> <dest_name=src_name>...
# Copy files into a Docker volume owned by <uid>, keys mode 600, certs 644.
# Streams a tar over stdin so host file ownership and permissions don't matter.
tls_volume() {
  local volume="$1" uid="$2" image="$3" src="$4"
  shift 4
  local staging pair
  staging="$(mktemp -d)"
  for pair in "$@"; do
    cp "$src/${pair#*=}" "$staging/${pair%%=*}"
  done
  docker volume create "$volume" >/dev/null
  tar -C "$staging" -cf - . | docker run -i --rm --user 0:0 --entrypoint sh \
    -v "$volume:/dst" "$image" -c \
    "tar -xf - -C /dst && chown -R $uid:$uid /dst && chmod 755 /dst && chmod 644 /dst/*.crt && chmod 600 /dst/*.key"
  rm -rf "$staging"
}
