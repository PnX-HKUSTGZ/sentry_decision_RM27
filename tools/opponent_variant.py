#!/usr/bin/env python3
# Copy a saved Arena strategy and override its team lineup, recomputing the
# manifest version.  Only for controlled comparisons that need both sides on
# the same chassis: changing an opponent's sentry model disables the branches
# its strategy takes for 2771 / 2772, so evaluation must keep native lineups
# (run.py runs free-battle lineups by default).
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIBRARY = REPO / "arena/runtime/arena-strategies/strategies"


def resolve_source(value: str) -> Path:
    path = Path(value).expanduser()
    if path.is_dir():
        return path.resolve()
    candidate = LIBRARY / value
    if candidate.is_dir():
        return candidate
    raise SystemExit(f"Unknown strategy: {value} (not a directory and not in {LIBRARY})")


def write_json(path: Path, value: dict) -> None:
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="strategy directory or key under arena/runtime/arena-strategies/strategies")
    parser.add_argument("output", type=Path, help="destination directory (must not exist)")
    parser.add_argument("--set", action="append", default=[], metavar="SLOT=MODEL",
                        help="override a lineup slot, e.g. --set 7=2773 (repeatable)")
    parser.add_argument("--force", action="store_true", help="replace an existing output directory")
    args = parser.parse_args()

    source = resolve_source(args.source)
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("mode") != "team":
        raise SystemExit("Only team-mode strategies carry a shared lineup")
    lineup = {str(slot): int(model) for slot, model in (manifest.get("team_lineup") or {}).items()}
    if not lineup:
        raise SystemExit("Source manifest has no team_lineup")
    for item in args.set:
        slot, _, model = item.partition("=")
        if not slot.isdigit() or not model.isdigit():
            raise SystemExit(f"Bad --set {item!r}; expected SLOT=MODEL")
        if slot not in lineup:
            raise SystemExit(f"Slot {slot} is not part of this lineup: {sorted(lineup)}")
        lineup[slot] = int(model)

    output = args.output.resolve()
    if output.exists():
        if not args.force:
            raise SystemExit(f"Output exists: {output}")
        shutil.rmtree(output)
    output.mkdir(parents=True)
    for item in sorted(source.iterdir()):
        if item.is_file():
            shutil.copy2(item, output / item.name)

    manifest["team_lineup"] = lineup
    manifest.pop("version", None)
    version = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()[:16]
    manifest["version"] = version
    write_json(output / "manifest.json", manifest)

    app = sorted((REPO / "arena/runtime").glob("*/opt/Arena-1/resources/runtime/app"))[-1]
    sys.path.insert(0, str(app))
    from rmuc_arena.submissions import load_submission  # noqa: E402

    load_submission(output)
    print(f"wrote {output}")
    print(f"  lineup {lineup}")
    print(f"  version {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())