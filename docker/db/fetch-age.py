"""Download an age release, verify its SHA-256, extract age and age-keygen.

Usage: fetch-age.py VERSION ARCH SHA256_AMD64 SHA256_ARM64 OUT_DIR
Fails (non-zero exit) on an unsupported architecture or a checksum mismatch.
"""

import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path


def main(version: str, arch: str, sha_amd64: str, sha_arm64: str, out_dir: str) -> int:
    expected = {"amd64": sha_amd64, "arm64": sha_arm64}.get(arch)
    if expected is None:
        print(f"unsupported architecture: {arch}", file=sys.stderr)
        return 1
    url = (
        f"https://github.com/FiloSottile/age/releases/download/{version}/"
        f"age-{version}-linux-{arch}.tar.gz"
    )
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 - fixed https URL
        payload = response.read()
    actual = hashlib.sha256(payload).hexdigest()
    if actual != expected:
        print(f"checksum mismatch for {url}: {actual} != {expected}", file=sys.stderr)
        return 1
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        for name in ("age", "age-keygen"):
            member = archive.getmember(f"age/{name}")
            data = archive.extractfile(member)
            if data is None:
                print(f"{name} missing from archive", file=sys.stderr)
                return 1
            (out / name).write_bytes(data.read())
            (out / name).chmod(0o755)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
