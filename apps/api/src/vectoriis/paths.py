"""Locations of repository resources, independent of the package install path."""
import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent


def repository_root() -> Path:
    configured = os.getenv("VECTORIIS_ROOT")
    if configured:
        root = Path(configured).expanduser()
        if not root.is_absolute() or not root.is_dir():
            raise RuntimeError("VECTORIIS_ROOT must point to an existing absolute directory")
        return root.resolve()
    # Editable installs can run outside the checkout's working directory.
    for candidate in (*PACKAGE_ROOT.parents, Path.cwd(), *Path.cwd().parents):
        if (candidate / "config.env").is_file() and (candidate / "reference").is_dir():
            return candidate
    raise RuntimeError("Cannot locate repository resources; set VECTORIIS_ROOT to the checkout root")


REPO_ROOT = repository_root()
API_ROOT = REPO_ROOT / "apps" / "api"
