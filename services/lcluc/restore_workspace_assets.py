"""Restore the workspace's pinned local map assets to its runtime mount root."""

import argparse
import json
import os
import re
import shutil
import tempfile
from hashlib import file_digest
from pathlib import Path, PurePosixPath

SCHEMA = "sdss-lcluc-workspace-assets/1"
DEFAULT_MANIFEST = Path("evidence/ui/workspaces-5280/workspace-pins.json")
ASSET_ROOTS = (
    PurePosixPath("data/curated/explorer"),
    PurePosixPath("data/raw/explorer"),
    PurePosixPath("evidence/onemap_sentinel/audit-20261124/boundary"),
)
COVERAGE_EVIDENCE = PurePosixPath("evidence/westjava/annual-coverage-20261129.json")


def fingerprint(path):
    with path.open("rb") as file:
        return os.fstat(file.fileno()).st_size, file_digest(file, "sha256").hexdigest()


def restore(source_root, runtime_root, manifest, *, apply):
    if manifest.get("schema") != SCHEMA or not manifest.get("assets"):
        raise ValueError("Expected a nonempty LCLUC workspace asset manifest")
    missing = []
    seen = set()
    for asset in manifest["assets"]:
        value = asset["path"]
        relative = PurePosixPath(value)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or ":" in value
            or chr(92) in value
            or (
                relative != COVERAGE_EVIDENCE
                and not any(relative.is_relative_to(root) for root in ASSET_ROOTS)
            )
            or value.casefold() in seen
        ):
            raise ValueError(f"Unexpected or duplicate asset path: {value}")
        seen.add(value.casefold())
        length, digest = asset["bytes"], asset["sha256"]
        if type(length) is not int or length <= 0 or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"Invalid asset pin: {value}")
        source = (source_root / relative).resolve(strict=True)
        target = (runtime_root / relative).resolve()
        if not source.is_relative_to(source_root) or not target.is_relative_to(runtime_root):
            raise ValueError(f"Asset resolves outside its declared root: {value}")
        expected = length, digest
        if fingerprint(source) != expected:
            raise ValueError(f"Source differs from the pinned asset: {value}")
        if not target.exists():
            missing.append((source, target, expected))
        elif fingerprint(target) != expected:
            raise ValueError(f"Conflicting runtime asset, preserved unchanged: {value}")

    if apply:
        # Make data available before its JSON indexes. Publish a new target atomically.
        for source, target, expected in sorted(missing, key=lambda row: row[1].suffix == ".json"):
            target.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary_name = tempfile.mkstemp(dir=target.parent, suffix=".pending")
            temporary = Path(temporary_name)
            try:
                with os.fdopen(handle, "wb") as output, source.open("rb") as input_file:
                    shutil.copyfileobj(input_file, output)
                if fingerprint(temporary) != expected:
                    raise ValueError(f"Copy differs from the pinned asset: {target}")
                try:
                    os.link(temporary, target)
                except FileExistsError:
                    if fingerprint(target) != expected:
                        raise
            finally:
                temporary.unlink(missing_ok=True)
    return {
        "mode": "APPLIED" if apply else "DRY_RUN",
        "objects": len(seen),
        "copy_files": len(missing),
        "copy_bytes": sum(expected[0] for _, _, expected in missing),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--runtime-root", required=True, type=Path)
    parser.add_argument("--manifest", default=DEFAULT_MANIFEST, type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        source_root = args.source_root.resolve(strict=True)
        runtime_root = args.runtime_root.resolve()
        result = restore(
            source_root, runtime_root, json.loads(args.manifest.read_bytes()), apply=args.apply
        )
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
