import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
K8S_DIR = REPO_ROOT / "infra" / "k8s"


def kustomize(path: Path) -> list[dict]:
    kubectl = shutil.which("kubectl")
    if kubectl is None:
        pytest.skip("kubectl is not installed")
    result = subprocess.run(  # noqa: S603
        [kubectl, "kustomize", str(path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


@pytest.fixture(scope="session")
def local_manifests(tmp_path_factory) -> list[dict]:
    """Render the local overlay from a scratch copy with throwaway secrets."""
    work = tmp_path_factory.mktemp("k8s") / "k8s"
    shutil.copytree(K8S_DIR, work, ignore=shutil.ignore_patterns(".secrets"))
    secrets_dir = work / "overlays" / "local" / ".secrets"
    for script, target in (("gen-secrets.sh", secrets_dir), ("gen-certs.sh", secrets_dir / "tls")):
        subprocess.run(
            ["bash", str(REPO_ROOT / "scripts" / script), str(target)],
            check=True,
            capture_output=True,
        )
    return kustomize(work / "overlays" / "local")


@pytest.fixture(scope="session")
def base_manifests() -> list[dict]:
    return kustomize(K8S_DIR / "base")
