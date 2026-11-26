#!/usr/bin/env python3
# Closed-loop Arena run: the red sentry is driven by the decision bridge.
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "arena/python"))

from sentry_arena.bridge_client import BridgeClient  # noqa: E402
from sentry_arena.executor import Executor  # noqa: E402
from sentry_arena.obs import extract  # noqa: E402


def find_arena_app() -> Path:
    matches = sorted((REPO / "arena/runtime").glob("*/opt/Arena-1/resources/runtime/app"))
    if not matches:
        raise SystemExit("Arena runtime not found; extract the deb under arena/runtime/")
    return matches[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--policy", choices=("rule", "utility"), default="utility")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--opponent", default=None, help="saved Arena strategy key")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    app = find_arena_app()
    sys.path.insert(0, str(app))
    from rmuc_arena import sdk  # noqa: E402
    from rmuc_arena.env import ArenaEnv  # noqa: E402

    config = args.config
    if config is None:
        config = REPO / ("config/profiles_arena_rule.yaml" if args.policy == "rule" else "config/profiles_arena_utility.yaml")
    output = args.output or REPO / f"arena/records/run-{args.policy}-{args.duration}s-seed{args.seed}.jsonl"
    output.parent.mkdir(parents=True, exist_ok=True)

    opponent = None
    if args.opponent:
        from rmuc_arena.catalog import resolve_strategy  # noqa: E402
        opponent = str(resolve_strategy(args.opponent))

    env = ArenaEnv(season="2027", duration=args.duration, compact=False,
                   opponent=opponent, sandbox="trusted-local")
    executor = Executor(sdk, speed=args.speed)
    tasks: Counter[str] = Counter()
    steps = 0
    final = None
    try:
        state = env.reset(seed=args.seed)
        nav = {"reached": False, "failed": False}
        with BridgeClient(config=config) as bridge, output.open("w", encoding="utf-8") as log:
            while True:
                obs = state["observations"]["red"]
                compact = extract(obs)
                decision = bridge.step(compact, nav=nav)
                action, nav = executor.act(obs, decision)
                tasks[(decision.get("task") or {}).get("id", "<idle>")] += 1
                sentry = next(robot for robot in obs["robots"] if robot["slot"] == 7)
                log.write(json.dumps({
                    "time": compact["time"],
                    "sentry": {"x": sentry["x"], "y": sentry["y"], "hp": sentry["hp"],
                               "ammo": sentry["ammo"], "alive": sentry["alive"]},
                    "decision": decision,
                    "action": action,
                    "nav": nav,
                }, ensure_ascii=False) + "\n")
                steps += 1
                if state.get("terminated") or state.get("truncated"):
                    final = state
                    break
                if compact["time"] >= args.duration:
                    break
                state = env.step({"red": {"7": action}, "blue": {}})
    finally:
        env.close()

    info = (final or {}).get("info", {})
    print(f"steps={steps} time={compact['time']:.1f}s tasks={dict(tasks)}")
    print(f"winner={info.get('winner')} reason={info.get('reason')}")
    print(f"log={output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
