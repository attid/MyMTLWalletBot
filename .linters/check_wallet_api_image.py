"""Ensure the wallet-api image contains every module it imports.

`wallet_api/.dockerignore` is an allowlist: it starts with `*` and re-adds files
with `!name`. `Dockerfile.wallet-api` copies `*.py` from that context, so a module
that is imported but not allowlisted is silently absent from the image and the
container crashes on import at startup. CI tests the source tree, not the image.

Rule: every module imported by an allowlisted `*.py` file that resolves to a local
file in `wallet_api/` must be allowlisted too.
"""

from __future__ import annotations

import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = ROOT / "wallet_api"
DOCKERIGNORE = PACKAGE_DIR / ".dockerignore"

EXCLUDE_ALL = {"*", "**"}


def parse_allowlist(text: str) -> tuple[bool, set[str]]:
    """Return (is_allowlist, allowed names) from .dockerignore content."""
    allowed: set[str] = set()
    exclude_all = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line in EXCLUDE_ALL:
            exclude_all = True
            continue
        if line.startswith("!"):
            name = line[1:].strip().strip("/")
            if name:
                allowed.add(name)
    return exclude_all, allowed


def local_imports(path: Path, package_dir: Path) -> set[str]:
    """Top-level names imported by `path` that exist as local modules/packages."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    candidates: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                candidates.add(alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                candidates.add(node.module.split(".", 1)[0])
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            candidates.add(node.args[0].value.split(".", 1)[0])

    local: set[str] = set()
    for name in candidates:
        if (package_dir / f"{name}.py").is_file() or (
            package_dir / name / "__init__.py"
        ).is_file():
            local.add(name)
    return local


def find_missing_modules(package_dir: Path, dockerignore_text: str) -> list[str]:
    """List `file.py -> missing_module` pairs for allowlisted files."""
    exclude_all, allowed = parse_allowlist(dockerignore_text)
    if not exclude_all:
        return []

    missing: list[str] = []
    for entry in sorted(allowed):
        if entry.startswith("**"):
            continue
        source = package_dir / entry
        if not source.is_file() or source.suffix != ".py":
            continue
        for module in sorted(local_imports(source, package_dir)):
            shipped_as = f"{module}.py" if (package_dir / f"{module}.py").is_file() else f"{module}/"
            if shipped_as in allowed or module in allowed:
                continue
            missing.append(f"{entry} -> {shipped_as}")
    return missing


def main() -> int:
    missing = find_missing_modules(PACKAGE_DIR, DOCKERIGNORE.read_text(encoding="utf-8"))
    if missing:
        print("Wallet API image content check failed.")
        print("These imports are not allowlisted in wallet_api/.dockerignore:")
        for item in missing:
            imported_by, module = item.split(" -> ", 1)
            print(
                f"- {imported_by} imports `{module}` but the image will not contain it. "
                f"Fix: add `!{module}` to wallet_api/.dockerignore."
            )
        return 1

    print("Wallet API image content checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
