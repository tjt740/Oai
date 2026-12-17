#!/usr/bin/env python3
"""Increment the display version and synchronize Python/npm package versions."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION_PATTERN = re.compile(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?$")


def next_version(value: str) -> str:
    """Use 1.9 -> 1.10 -> 2.0; discard any previous patch component."""
    match = VERSION_PATTERN.fullmatch(value.strip())
    if not match:
        raise ValueError(f"Invalid version: {value!r}")
    major = int(match.group(1))
    minor = int(match.group(2) or 0) + 1
    if minor > 10:
        major += 1
        minor = 0
    return f"{major}.{minor}"


def npm_version(display_version: str) -> str:
    major, minor = display_version.split(".")
    return f"{major}.{minor}.0"


def replace_once(content: str, pattern: str, replacement: str, path: Path) -> str:
    updated, count = re.subn(pattern, replacement, content, count=1, flags=re.MULTILINE)
    if count != 1:
        raise ValueError(f"Could not locate the project version in {path}")
    return updated


def update_json_version(path: Path, version: str, lockfile: bool = False) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = version
    if lockfile:
        data["packages"][""]["version"] = version
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def update_files(display_version: str) -> None:
    (ROOT / "VERSION").write_text(display_version + "\n", encoding="utf-8")

    pyproject = ROOT / "pyproject.toml"
    pyproject.write_text(
        replace_once(
            pyproject.read_text(encoding="utf-8"),
            r'^(version = ")[^"]+(")$',
            rf"\g<1>{display_version}\g<2>",
            pyproject,
        ),
        encoding="utf-8",
    )

    uv_lock = ROOT / "uv.lock"
    uv_lock.write_text(
        replace_once(
            uv_lock.read_text(encoding="utf-8"),
            r'^(name = "chatgpt2api"\nversion = ")[^"]+(")$',
            rf"\g<1>{display_version}\g<2>",
            uv_lock,
        ),
        encoding="utf-8",
    )

    package_version = npm_version(display_version)
    update_json_version(ROOT / "web-vue" / "package.json", package_version)
    update_json_version(ROOT / "web-vue" / "package-lock.json", package_version, lockfile=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="preview the next version without changing files")
    args = parser.parse_args()

    current = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    upcoming = next_version(current)
    print(f"{current} -> {upcoming}")
    if not args.print:
        update_files(upcoming)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
