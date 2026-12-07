#!/usr/bin/env python3
"""Generate and validate the Arena-1 RMUC 2027 map profile.

The ROS/Gazebo map and Arena-1 use different origins and opposite y axes.
A rigid transform (reflection + translation) is fitted from the 2027
structural points:

    arena_x = our_x + 14.0667
    arena_y = 9.2417 - our_y

All five structural points land inside the corresponding Arena zones.  The
offset from the Arena zone reference point is reported per point; it is not
zero because the local points are tactical standing/card points, not zone
centres.  The transform is applied to every named point; yaw is negated
because the transform reflects the y axis.

The Arena rules are read from the extracted runtime by default.  If that is
not present, pass --arena-rules explicitly.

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

# Arena base reference points.  The four outpost tactical points are nudged
# 0.3 m toward the respective base, and the two fort points 0.2 m, to match
# the real-robot stand positions; this is a local-evaluation adjustment, not
# a change to the Arena zone.
BASE_REF = {"red": (2.411, 7.500), "blue": (25.589, 7.500)}
BASE_NUDGE = {
    "own_outpost_buff": ("red", 0.3),
    "own_outpost_side": ("red", 0.3),
    "enemy_outpost_buff": ("blue", 0.3),
    "enemy_outpost_side": ("blue", 0.3),
    "own_fort": ("red", 0.2),
    "enemy_fort": ("blue", 0.2),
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


def arena_zones(path: Path) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    arena = data["maps"]["rmuc2027"]
    return {zone["id"]: zone for zone in arena["zones"]}


def default_arena_rules() -> Path:
    """The extracted Arena runtime's rules, if present."""
    matches = sorted(
        (REPO / "arena/runtime").glob(
            "*/opt/Arena-1/resources/runtime/app/config/rules.json"
        )
    )
    return matches[-1] if matches else REPO / ".research/Arena-1/config/rules.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=REPO / "config/maps/RMUC27.yaml")
    parser.add_argument(
        "--arena-rules",
        type=Path,
        default=None,
        help="Arena config/rules.json; defaults to the extracted runtime",
    )
    parser.add_argument("--output", type=Path, default=REPO / "config/maps/RMUC27_arena.yaml")
    parser.add_argument("--check", action="store_true", help="validate without writing")
    args = parser.parse_args()

    arena_rules = args.arena_rules or default_arena_rules()
    if not arena_rules.is_file():
        raise SystemExit(f"missing Arena rules: {arena_rules}")
    points = load_points(args.source)
    zones = arena_zones(arena_rules)

    rows = []
    failures = []
    max_offset = 0.0
    for name, values in points:
        x, y = float(values[0]), float(values[1])
        yaw = float(values[2]) if len(values) >= 3 else 0.0
        radius = float(values[3]) if len(values) >= 4 else None
        ax, ay = transform(x, y)
        if name in BASE_NUDGE:
            team, amount = BASE_NUDGE[name]
            bx, by = BASE_REF[team]
            length = math.hypot(bx - ax, by - ay)
            if length > 1e-9:
                ax += (bx - ax) / length * amount
                ay += (by - ay) / length * amount
        if not (math.isfinite(ax) and math.isfinite(ay)):
            failures.append(f"{name}: non-finite transform")
        zone_id = ZONE_CHECKS.get(name)
        offset = None
        if zone_id:
            zone = zones.get(zone_id)
            poly = (zone or {}).get("polygon") or (zone or {}).get("points")
            if zone is None or not poly:
                failures.append(f"{name}: missing Arena zone {zone_id}")
            elif not point_in_polygon(poly, ax, ay):
                failures.append(f"{name}: ({ax:.2f}, {ay:.2f}) outside {zone_id}")
            else:
                cx, cy = float(zone.get("x", 0.0)), float(zone.get("y", 0.0))
                offset = math.hypot(ax - cx, ay - cy)
                max_offset = max(max_offset, offset)
        rows.append((name, ax, ay, -yaw, radius, zone_id, offset))

    print(f"{'name':24s} {'arena_x':>7s} {'arena_y':>7s} {'zone':12s} {'zone_dx':>8s}")
    for name, ax, ay, yaw, radius, zone_id, offset in rows:
        suffix = f" r={radius:.2f}" if radius is not None else ""
        zone = zone_id or "-"
        off = f"{offset:8.3f}" if offset is not None else "       -"
        print(f"{name:24s} {ax:7.3f} {ay:7.3f} {zone:12s} {off}{suffix}")

    if failures:
        print("\nFAILED:", file=sys.stderr)
        for failure in failures:
            print("  " + failure, file=sys.stderr)
        return 1
    print(f"\nall structural points inside their Arena zones; max zone-centre offset {max_offset:.3f} m")

    if args.check:
        return 0

    lines = [
        "# RMUC 2027 Arena-1 地图点位（Arena 世界坐标，单位米）。",
        "# 由 arena/python/sentry_arena/calibrate_map.py 生成，勿手改。",
        f"# 源：{args.source.relative_to(REPO)}",
        f"# 变换：arena_x = x + {TX:.4f}，arena_y = {TY:.4f} - y（y 轴反射）。",
        f"# 5 个结构点均落在对应 Arena zone 内；与 zone 参考点最大偏移 {max_offset:.3f} m。",
        "# 偏移非零是正常的：本地点是战术站位/增益卡点，不一定是 zone 中心。",
        "# 本地评估：4 个前哨点各向基地方向平移 0.3 m，2 个堡垒点各平移 0.2 m。",
        "frame_id: map",
        "points:",
    ]
    for name, ax, ay, yaw, radius, zone_id, offset in rows:
        if radius is None:
            lines.append(f"  {name}: [{ax:.3f}, {ay:.3f}, {yaw:.3f}]")
        else:
            lines.append(f"  {name}: [{ax:.3f}, {ay:.3f}, {yaw:.3f}, {radius:.3f}]")
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
