from __future__ import annotations

import tomllib
from pathlib import Path


def find_root(start: Path) -> Path:
    """Walk up until the Reelix project root (reelix.toml) is found."""
    start = start.resolve()
    for candidate in (start, *start.parents):
        if (candidate / "reelix.toml").is_file():
            return candidate
    return start


def load_config(project: Path) -> dict:
    root = find_root(project)
    with open(root / "reelix.toml", "rb") as fh:
        return tomllib.load(fh)


def data_dir(config: dict) -> Path:
    return Path(config.get("paths", {}).get(
        "data_dir", "D:/data-stocks-read-only-not-delete-anything"
    ))
