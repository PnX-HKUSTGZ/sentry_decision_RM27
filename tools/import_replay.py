#!/usr/bin/env python3
# Import Arena replay JSON files into the desktop data store so the 8777
# match list can play them.  Replays written by arena/python/.../run.py carry
# neutral team names; this fixes the display metadata and copies the file into
# .arena_data/replays/ with an absolute path.
from __future__ import annotations

import argparse
import datetime
import json
import shutil
import sqlite3
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replays", nargs="+", type=Path)
    parser.add_argument("--data-dir", type=Path, default=REPO / "arena/records/gui-data")
    parser.add_argument("--red", default="sentry-utility-gui")
    parser.add_argument("--red-display", default="【我们的哨兵】C++ 策略")
    parser.add_argument("--move", action="store_true", help="移动而不是复制回放文件，省磁盘")
    args = parser.parse_args()

    data = args.data_dir.resolve()
    replays = data / ".arena_data/replays"
    replays.mkdir(parents=True, exist_ok=True)
    db_path = data / ".arena_data/arena.sqlite3"
    db = sqlite3.connect(db_path, timeout=10)
    imported = []
    for path in args.replays:
        payload = json.loads(path.read_text(encoding="utf-8"))
        metadata = payload.get("metadata") or {}
        result = payload.get("result") or {}
        match_id = uuid.uuid4().hex[:16]
        teams = metadata.setdefault("teams", {})
        red = teams.setdefault("red", {})
        red.update({"name": args.red, "version": red.get("version", "c++-utility"),
                    "mode": "team", "display_name": args.red_display,
                    "agent": {"provider": "deepseek", "model": "internal-eval"}})
        blue = teams.setdefault("blue", {})
        blue.setdefault("display_name", blue.get("name", "opponent"))
        blue.setdefault("version", "external")
        blue.setdefault("mode", "team")
        metadata["teams"] = teams
        metadata["test_match"] = True
        metadata.setdefault("match_mode", "standard")
        metadata["match_id"] = match_id
        result.setdefault("policy_errors", 0)
        destination = replays / f"{match_id}.json"
        if args.move:
            shutil.move(str(path), destination)
        else:
            shutil.copyfile(path, destination)
        db.execute(
            "INSERT INTO matches(id,created_at,status,metadata,result,replay_path) VALUES(?,?,?,?,?,?)",
            (match_id, datetime.datetime.now(datetime.timezone.utc).isoformat(), "finished",
             json.dumps(metadata, ensure_ascii=False), json.dumps(result, ensure_ascii=False),
             str(destination)),
        )
        imported.append((match_id, path.name, result.get("winner"), result.get("time")))
    db.commit()
    db.close()
    for match_id, name, winner, time in imported:
        print(f"{match_id}  {name}  winner={winner} time={time}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())