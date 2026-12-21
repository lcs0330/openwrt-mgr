#!/usr/bin/env python3
"""Align version across manifest, docker-compose and (optionally) an FPK dir.

Usage:
  python3 scripts/sync-version.py 1.0.0
  python3 scripts/sync-version.py 1.0.0 --dir fpk-build

Updates:
  - manifest: version=<V>
  - app/docker/docker-compose.yaml: image: ...:<V>
"""
import argparse
import re
from pathlib import Path


def update_manifest(root: Path, version: str) -> None:
    path = root / "manifest"
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^version\s*=.*$", f"version = {version}", text, count=1)
    path.write_text(text, encoding="utf-8")
    print(f"manifest -> {version}")


def update_compose(root: Path, version: str) -> None:
    path = root / "app/docker/docker-compose.yaml"
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    # Replace the tag after the last colon on the image line.
    text = re.sub(
        r"(?m)^(\s*image:\s*)([^\s:]+):[^\s]+$",
        lambda m: f"{m.group(1)}{m.group(2)}:{version}",
        text, count=1,
    )
    path.write_text(text, encoding="utf-8")
    print(f"compose image -> :{version}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    parser.add_argument("--dir", default=".", help="package root directory")
    args = parser.parse_args()

    root = Path(args.dir).resolve()
    update_manifest(root, args.version)
    update_compose(root, args.version)


if __name__ == "__main__":
    main()
