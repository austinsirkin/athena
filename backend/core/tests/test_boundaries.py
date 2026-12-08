"""Module boundaries, enforced.

Athena is one Django service built from modules that only talk to each other
through their public service functions. These tests read every import
(including ones inside functions) and fail when a module reaches somewhere
the map below doesn't allow, so the boundaries can't erode quietly and any
module can later be lifted out into its own service.

Layers, lowest first (a module may use the ones listed for it):

    core        shared plumbing: ids, errors, crypto, text, the entity registry
    audit       the history log                         -> core
    tagging     tags, categories, review steps          -> core, audit, accounts*
    attributes  custom fields                           -> core, audit, accounts*
    accounts    users, roles, sign-in                   -> core, audit, tagging, attributes
    projects    projects and their workflow             -> the above
    cases       cases, review order, board moves        -> the above + projects
    api         HTTP only (DRF): views, serializers     -> everything
    athena      settings and URL roots                  -> core, api

    * only ``accounts.models`` and ``accounts.permissions`` (the User model
      and role checks), never the account services, which build on tags and
      custom fields.

Only ``api`` (and ``athena``) may import Django REST framework, so domain
code stays free of HTTP concerns. Names starting with ``_`` are private to
their module.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APPS = (
    "core",
    "audit",
    "tagging",
    "attributes",
    "accounts",
    "projects",
    "cases",
    "api",
    "athena",
)
DOMAIN = {"core", "audit", "tagging", "attributes", "accounts", "projects", "cases"}
ALLOWED: dict[str, set[str]] = {
    "core": set(),
    "audit": {"core"},
    "tagging": {"core", "audit", "accounts"},
    "attributes": {"core", "audit", "accounts"},
    "accounts": {"core", "audit", "tagging", "attributes"},
    "projects": {"core", "audit", "accounts", "tagging", "attributes"},
    "cases": {"core", "audit", "accounts", "tagging", "attributes", "projects"},
    "api": set(APPS),
    "athena": {"core", "api"},
}
ACCOUNTS_BASE = ("accounts.models", "accounts.permissions")
HTTP_LIBRARIES = ("rest_framework", "drf_spectacular")


def is_production_code(path: Path) -> bool:
    parts = path.relative_to(ROOT).parts
    return not ("tests" in parts or "migrations" in parts or path.name == "testing.py")


def source_files() -> list[Path]:
    return sorted(p for app in APPS for p in (ROOT / app).rglob("*.py") if is_production_code(p))


def module_name(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def resolve(module: str, node: ast.ImportFrom, *, is_package: bool = False) -> str:
    """The absolute module an ``import from`` names, relative ones included."""
    if node.level == 0:
        return node.module or ""
    package = module.split(".") if is_package else module.split(".")[:-1]
    base = package[: len(package) - (node.level - 1)]
    return ".".join([*base, node.module] if node.module else base)


def imports(path: Path) -> list[tuple[str, list[str]]]:
    """(imported module, names) for every import statement in ``path``."""
    tree = ast.parse(path.read_text(), filename=str(path))
    module, is_package = module_name(path), path.name == "__init__.py"
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(alias.name, []) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            target = resolve(module, node, is_package=is_package)
            found.append((target, [alias.name for alias in node.names]))
    return found


def edges() -> list[tuple[str, str, list[str], Path]]:
    result = []
    for path in source_files():
        source_app = path.relative_to(ROOT).parts[0]
        for target, names in imports(path):
            result.append((source_app, target, names, path))
    return result


EDGES = edges()


def test_the_scan_sees_the_code():
    assert len(source_files()) > 50
    assert any(target.startswith("tagging.services") for _, target, _, _ in EDGES)


@pytest.mark.parametrize("app", sorted(ALLOWED))
def test_modules_only_use_the_layers_below_them(app):
    wrong = sorted(
        f"{path.relative_to(ROOT)} imports {target}"
        for source, target, _, path in EDGES
        if source == app
        and target.split(".")[0] in APPS
        and target.split(".")[0] != app
        and target.split(".")[0] not in ALLOWED[app]
    )
    assert wrong == []


@pytest.mark.parametrize("app", ["tagging", "attributes"])
def test_lower_modules_use_only_the_user_model_and_role_checks(app):
    wrong = sorted(
        f"{path.relative_to(ROOT)} imports {target}"
        for source, target, _, path in EDGES
        if source == app and target.startswith("accounts") and target not in ACCOUNTS_BASE
    )
    assert wrong == []


@pytest.mark.parametrize("app", sorted(DOMAIN))
def test_domain_code_is_free_of_http(app):
    wrong = sorted(
        f"{path.relative_to(ROOT)} imports {target}"
        for source, target, _, path in EDGES
        if source == app and target.split(".")[0] in HTTP_LIBRARIES
    )
    assert wrong == []


def test_no_module_uses_another_modules_private_names():
    wrong = sorted(
        f"{path.relative_to(ROOT)} imports {name} from {target}"
        for source, target, names, path in EDGES
        if target.split(".")[0] in APPS and target.split(".")[0] != source
        for name in names
        if name.startswith("_") and not name.startswith("__")
    )
    assert wrong == []


@pytest.mark.parametrize(
    ("module", "is_package", "source", "expected"),
    [
        ("accounts.services.profile", False, "from ..models import Role", "accounts.models"),
        ("accounts.services.profile", False, "from .roles import x", "accounts.services.roles"),
        ("accounts.services", True, "from .roles import x", "accounts.services.roles"),
        ("api.views.cases", False, "from .. import presenters", "api"),
        ("cases.review", False, "from tagging.rules import StepChange", "tagging.rules"),
    ],
)
def test_resolve(module, is_package, source, expected):
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.ImportFrom)
    assert resolve(module, node, is_package=is_package) == expected
