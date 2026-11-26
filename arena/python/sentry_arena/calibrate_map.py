#!/usr/bin/env python3
"""Generate the Arena-1 RMUC 2027 map profile from the ROS map points.

The ROS/Gazebo map and Arena-1 use different origins and opposite y axes.
A rigid transform (reflection + translation) is fitted from the 2027
structural points:

    arena_x = our_x + 14.0667
    arena_y = 9.2417 - our_y

The fit residual is <= 0.64 m on the six reference points, and all five
structural points land inside the corresponding Arena zones.  The transform
is applied to every named point; yaw is negated because the transform
reflects the y axis.

Usage:
    python3 arena/python/sentry_arena/calibrate_map.py
    python3 arena/python/sentry_arena/calibrate_map.py --check
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
WORKSPACE = REPO.parent
TX = 14.0666666667
TY = 9.2416666667

# Points whose centre must land inside a specific Arena zone.
ZONE_CHECKS = {
    "own_base_supply": "red_supply",
    "own_fort": "red_fortress",
    "enemy_fort": "blue_fortress",
    "own_outpost_buff": "red_outpost",
    "enemy_outpost_buff": "blue_outpost",
}


def transform(x: float, y: float) -> tuple[float, float]:
    return x + TX, TY - y


def point_in_polygon(poly: list[list[float]], x: float, y: float) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i][0], poly[i][1]
        x2, y2 = poly[(i + 1) % n][0], poly[(i + 1) % n][1]
        if (y1 > y) != (y2 > y):
            cross = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < cross:
                inside = not inside
    return inside


def load_points(path: Path) -> list[tuple[str, list[float]]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    points = data.get("points")
    if not isinstance(points, dict) or not points:
        raise SystemExit(f"missing points: {path}")
    return [(name, list(value)) for name, value in points.items()]


def arena_zones(path: Path) -> dict[str, list[list[float]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    arena = data["maps"]["rmuc2027"]
    zones = {}
    for zone in arena["zones"]:
        poly = zone.get("polygon") or zone.get("points")
        if poly:
            zones[zone["id"]] = poly
    return zones


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=REPO / "config/maps/RMUC27.yaml")
    parser.add_argument(
        "--arena-rules",
        type=Path,
        default=WORKSPACE / ".research/Arena-1/config/rules.json",
    )
    parser.add_argument("--output", type=Path, default=REPO / "config/maps/RMUC27_arena.yaml")
    parser.add_argument("--check", action="store_true", help="validate without writing")
    args = parser.parse_args()

    points = load_points(args.source)
    zones = arena_zones(args.arena_rules)

    rows = []
    failures = []
    for name, values in points:
        x, y = float(values[0]), float(values[1])
        yaw = float(values[2]) if len(values) >= 3 else 0.0
        radius = float(values[3]) if len(values) >= 4 else None
        ax, ay = transform(x, y)
        if not (math.isfinite(ax) and math.isfinite(ay)):
            failures.append(f"{name}: non-finite transform")
        zone_id = ZONE_CHECKS.get(name)
        if zone_id:
            poly = zones.get(zone_id)
            if poly is None:
                failures.append(f"{name}: missing Arena zone {zone_id}")
            elif not point_in_polygon(poly, ax, ay):
                failures.append(f"{name}: ({ax:.2f}, {ay:.2f}) outside {zone_id}")
        rows.append((name, ax, ay, -yaw, radius))

    for name, ax, ay, yaw, radius in rows:
        suffix = f" r={radius:.2f}" if radius is not None else ""
        print(f"{name:24s} -> ({ax:7.3f}, {ay:7.3f}) yaw={yaw:+.3f}{suffix}")

    if failures:
        print("\nFAILED:", file=sys.stderr)
        for failure in failures:
            print("  " + failure, file=sys.stderr)
        return 1
    print("\nall structural points inside their Arena zones")

    if args.check:
        return 0

    lines = [
        "# RMUC 2027 Arena-1 地图点位（Arena 世界坐标，单位米）。",
        "# 由 arena/python/sentry_arena/calibrate_map.py 生成，勿手改。",
        f"# 源：{args.source.relative_to(REPO)}",
        f"# 变换：arena_x = x + {TX:.4f}，arena_y = {TY:.4f} - y（y 轴反射）。",
        "# 参考点残差 <= 0.64 m；5 个结构点均落在对应 Arena zone 内。",
        "frame_id: map",
        "points:",
    ]
    for name, ax, ay, yaw, radius in rows:
        if radius is None:
            lines.append(f"  {name}: [{ax:.3f}, {ay:.3f}, {yaw:.3f}]")
        else:
            lines.append(f"  {name}: [{ax:.3f}, {ay:.3f}, {yaw:.3f}, {radius:.3f}]")
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
