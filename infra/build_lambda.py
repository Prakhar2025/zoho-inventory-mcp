"""Build the Lambda deployment bundle for the console backend.

Produces infra/.aws-lambda-build/bundle.zip containing:
  - third-party deps (fastapi, uvicorn, httpx, mcp, pydantic, strands, mangum)
    compiled for manylinux2014 x86_64 / Python 3.12 (boto3/botocore excluded)
  - our packages: zoho_inventory_mcp/, agent/runner.py, console/ (backend,
    events, handler, quota, static/)

By default, if cached third-party wheels already exist in `bundle/`, only our
own source folders are refreshed so mobile data usage for downloads is 0 MB.
Pass `--fresh` to reinstall wheels from PyPI.

    .venv/Scripts/python infra/build_lambda.py [--fresh]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

INFRA_DIR = Path(__file__).resolve().parent
REPO_ROOT = INFRA_DIR.parent
BUILD_DIR = INFRA_DIR / ".aws-lambda-build"
BUNDLE_ROOT = BUILD_DIR / "bundle"
ZIP_PATH = BUILD_DIR / "bundle.zip"

# Lambda runtime provides these; bundling our own copies risks version drift.
RUNTIME_PROVIDED = ("boto3", "botocore")

PACKAGES = [
    "fastapi",
    "uvicorn",
    "httpx",
    "mcp",
    "pydantic",
    "pydantic-settings",
    "strands-agents",
    "mangum",
]


def _copy_app_code(bundle_root: Path) -> None:
    """Refresh only our own packages inside `bundle_root`."""
    for folder in ("zoho_inventory_mcp", "agent", "console"):
        target = bundle_root / folder
        if target.exists():
            shutil.rmtree(target)

    shutil.copytree(REPO_ROOT / "src" / "zoho_inventory_mcp", bundle_root / "zoho_inventory_mcp")

    agent_dir = bundle_root / "agent"
    agent_dir.mkdir()
    shutil.copy2(REPO_ROOT / "agent" / "__init__.py", agent_dir / "__init__.py")
    shutil.copy2(REPO_ROOT / "agent" / "runner.py", agent_dir / "runner.py")

    console_dir = bundle_root / "console"
    console_dir.mkdir()
    for name in ("__init__.py", "backend.py", "events.py", "handler.py", "quota.py"):
        shutil.copy2(REPO_ROOT / "console" / name, console_dir / name)
    shutil.copytree(REPO_ROOT / "console" / "static", console_dir / "static")


def build(fresh: bool = False) -> Path:
    has_cached_wheels = BUNDLE_ROOT.exists() and (BUNDLE_ROOT / "strands").exists()
    if fresh or not has_cached_wheels:
        if BUILD_DIR.exists():
            shutil.rmtree(BUILD_DIR)
        BUILD_DIR.mkdir(parents=True)

        print("installing dependencies for manylinux2014 x86_64 / py3.12 ...")
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--quiet",
                "--platform",
                "manylinux2014_x86_64",
                "--python-version",
                "3.12",
                "--only-binary=:all:",
                "--target",
                str(BUILD_DIR / "pkg"),
                *PACKAGES,
            ],
            check=True,
        )
        pkg = BUILD_DIR / "pkg"
        for name in RUNTIME_PROVIDED:
            for candidate in pkg.glob(name + "*"):
                shutil.rmtree(candidate) if candidate.is_dir() else candidate.unlink()
        BUNDLE_ROOT.mkdir(parents=True, exist_ok=True)
        shutil.copytree(pkg, BUNDLE_ROOT, dirs_exist_ok=True)
        shutil.rmtree(pkg)
    else:
        print("reusing cached wheels in infra/.aws-lambda-build/bundle (0 MB downloaded)")

    _copy_app_code(BUNDLE_ROOT)

    print("zipping bundle ...")
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(BUNDLE_ROOT.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                zf.write(path, path.relative_to(BUNDLE_ROOT).as_posix())

    print(f"bundle ready: {ZIP_PATH} ({ZIP_PATH.stat().st_size / 1e6:.2f} MB)")
    return ZIP_PATH


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", action="store_true", help="re-download all wheels from PyPI")
    args = parser.parse_args()
    build(fresh=args.fresh)
