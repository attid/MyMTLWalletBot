"""The wallet-api image must ship every module the shipped modules import.

`.dockerignore` is an allowlist, so a new module that is imported but not
allowlisted is missing from the image and the container crashes on import.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK_PATH = ROOT / ".linters" / "check_wallet_api_image.py"

import pytest


def load_check():
    spec = importlib.util.spec_from_file_location("check_wallet_api_image", CHECK_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def check():
    return load_check()


def write_package(tmp_path: Path, dockerignore: str, files: dict[str, str]) -> Path:
    (tmp_path / ".dockerignore").write_text(dockerignore, encoding="utf-8")
    for name, content in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return tmp_path


def test_repository_tree_is_complete(check):
    """Regression: `diagnostics.py` was imported but not allowlisted (2026-12)."""
    text = (ROOT / "wallet_api" / ".dockerignore").read_text(encoding="utf-8")
    assert check.find_missing_modules(ROOT / "wallet_api", text) == []


def test_allowlisted_importer_with_missing_module_is_reported(check, tmp_path):
    package = write_package(
        tmp_path,
        "*\n!app.py\n",
        {"app.py": "import diagnostics\nimport os\n", "diagnostics.py": "x = 1\n"},
    )
    assert check.find_missing_modules(
        package, (package / ".dockerignore").read_text()
    ) == ["app.py -> diagnostics.py"]


def test_allowlisted_module_is_not_reported(check, tmp_path):
    package = write_package(
        tmp_path,
        "*\n!app.py\n!diagnostics.py\n",
        {"app.py": "from diagnostics import span\n", "diagnostics.py": "span = 1\n"},
    )
    assert (
        check.find_missing_modules(package, (package / ".dockerignore").read_text())
        == []
    )


def test_from_import_and_dotted_import_are_resolved_to_top_level(check, tmp_path):
    package = write_package(
        tmp_path,
        "*\n!app.py\n",
        {
            "app.py": "from helpers.bits import x\nimport other.thing\n",
            "helpers/__init__.py": "",
            "other.py": "",
        },
    )
    missing = check.find_missing_modules(
        package, (package / ".dockerignore").read_text()
    )
    assert missing == ["app.py -> helpers/", "app.py -> other.py"]


def test_dynamic_import_module_string_is_checked(check, tmp_path):
    package = write_package(
        tmp_path,
        "*\n!app.py\n",
        {"app.py": 'import importlib\nimportlib.import_module("diagnostics")\n'},
    )
    (package / "diagnostics.py").write_text("x = 1\n", encoding="utf-8")
    assert check.find_missing_modules(
        package, (package / ".dockerignore").read_text()
    ) == ["app.py -> diagnostics.py"]


def test_external_and_stdlib_imports_are_ignored(check, tmp_path):
    package = write_package(
        tmp_path,
        "*\n!app.py\n",
        {"app.py": "import os\nfrom fastapi import FastAPI\nimport stellar_sdk.xdr\n"},
    )
    assert (
        check.find_missing_modules(package, (package / ".dockerignore").read_text())
        == []
    )


def test_files_not_in_image_are_not_scanned(check, tmp_path):
    """Tests stay out of the image, so their imports are irrelevant."""
    package = write_package(
        tmp_path,
        "*\n!app.py\n",
        {"app.py": "x = 1\n", "test_app.py": "import diagnostics\n"},
    )
    assert (
        check.find_missing_modules(package, (package / ".dockerignore").read_text())
        == []
    )


def test_allowlisted_file_missing_locally_is_skipped(check, tmp_path):
    """CI copies some files into the context only during the build."""
    package = write_package(
        tmp_path, "*\n!app.py\n!generated.py\n", {"app.py": "x = 1\n"}
    )
    assert (
        check.find_missing_modules(package, (package / ".dockerignore").read_text())
        == []
    )


def test_non_allowlist_dockerignore_is_skipped(check, tmp_path):
    package = write_package(
        tmp_path,
        ".venv\n__pycache__\n",
        {"app.py": "import diagnostics\n", "diagnostics.py": ""},
    )
    assert (
        check.find_missing_modules(package, (package / ".dockerignore").read_text())
        == []
    )
