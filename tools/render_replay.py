#!/usr/bin/env python3
"""Render a top-down MP4 from an Arena replay JSON."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, Rectangle  # noqa: E402


def load_task_map(path: Path | None) -> dict[int, str]:
    if path is None:
        return {}
    out: dict[int, str] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            task = (row.get("decision") or {}).get("task") or {}
            out[int(round(float(row["time"]) * 20))] = str(task.get("id") or "-")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--jsonl", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--start", type=float, default=180.0)
    parser.add_argument("--end", type=float, default=420.0)
    parser.add_argument("--stride", type=int, default=4)
    parser.add_argument("--fps", type=int, default=20)
    args = parser.parse_args()

    replay = json.loads(args.replay.read_text(encoding="utf-8"))
    frames = replay["frames"]
    tasks = load_task_map(args.jsonl)
    first = int(args.start * 20)
    last = min(int(args.end * 20), len(frames) - 1)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe",
        "-vcodec", "png", "-r", str(args.fps), "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(args.out),
    ]
    encoder = subprocess.Popen(command, stdin=subprocess.PIPE)
    assert encoder.stdin is not None

    fig, ax = plt.subplots(figsize=(12, 6.8), dpi=120)
    try:
        for index in range(first, last + 1, args.stride):
            frame = frames[index]
            ax.clear()
            ax.set_xlim(-0.5, 28.5)
            ax.set_ylim(-0.5, 15.5)
            ax.set_aspect("equal")
            ax.set_facecolor("#f2f2f2")
            ax.add_patch(Rectangle((0, 0), 28, 15, fill=False, lw=2, ec="#444"))
            ax.plot([14, 14], [0, 15], color="#bbb", lw=1, ls="--")
            for team, base in frame["bases"].items():
                color = "#c0392b" if team == "red" else "#2e86c1"
                ax.add_patch(Rectangle((base["x"] - 0.6, base["y"] - 0.6), 1.2, 1.2,
                                       color=color, alpha=0.35))
                ax.text(base["x"], base["y"], f"{team} base\n{base['hp']:.0f}",
                        ha="center", va="center", fontsize=7)
            for team, outpost in frame["outposts"].items():
                color = "#c0392b" if outpost.get("owner") == "red" else "#2e86c1"
                ax.plot(outpost["x"], outpost["y"], marker="D", ms=12, color=color, alpha=0.7)
                ax.text(outpost["x"], outpost["y"] - 0.9, f"{team} op\n{outpost['hp']:.0f}",
                        ha="center", va="top", fontsize=6)
            for robot in frame["robots"]:
                if not robot.get("alive"):
                    continue
                color = "#e74c3c" if robot["team"] == "red" else "#2980b9"
                size = 70 if int(robot["slot"]) == 7 else 32
                ax.scatter(robot["x"], robot["y"], s=size, c=color,
                           edgecolors="black" if int(robot["slot"]) == 7 else "none",
                           linewidths=1.2, zorder=5)
                if int(robot["slot"]) == 7:
                    ax.text(robot["x"], robot["y"] + 0.55, f"7 hp{robot['hp']:.0f}",
                            ha="center", fontsize=6, color=color, zorder=6)
            for projectile in frame.get("projectiles", []):
                ax.scatter(projectile.get("x", 0), projectile.get("y", 0), s=8,
                           c="#f1c40f", zorder=4)
            red = frame["teams"]["red"]
            blue = frame["teams"]["blue"]
            task = tasks.get(index, "-")
            ax.text(0.3, 14.6, f"t={frame['time']:6.1f}s  task={task}", fontsize=10, va="top")
            ax.text(27.7, 14.6, f"red ctl {red['control']:.0f} | blue ctl {blue['control']:.0f}",
                    fontsize=9, ha="right", va="top")
            ax.set_xticks([])
            ax.set_yticks([])
            fig.tight_layout(pad=0.2)
            fig.savefig(encoder.stdin, format="png")
            if index % 400 == 0:
                print(f"frame {index}/{last}", flush=True)
    finally:
        encoder.stdin.close()
        encoder.wait()
    print(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
