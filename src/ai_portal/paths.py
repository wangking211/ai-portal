from __future__ import annotations

from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parents[1]


def resource_dir(name: str) -> Path:
    packaged = PACKAGE_DIR / name
    if packaged.exists():
        return packaged
    repo = REPO_ROOT / name
    if repo.exists():
        return repo
    raise FileNotFoundError(f"missing packaged resource directory: {name}")
