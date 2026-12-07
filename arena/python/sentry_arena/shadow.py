#!/usr/bin/env python3
# Shadow-run the decision bridge against a real Arena match.
# The bridge sees real observations and emits decisions, but no action is applied.
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "arena/python"))

from sentry_arena.bridge_client import BridgeClient  # noqa: E402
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
    parser.add_argument("--config", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    app = find_arena_app()
    sys.path.insert(0, str(app))
    from rmuc_arena.env import ArenaEnv  # noqa: E402

    config = args.config
    if config is None:
        config = REPO / ("config/profiles_arena_rule.yaml" if args.policy == "rule" else "config/profiles_arena_utility.yaml")
    output = args.output or REPO / f"arena/records/shadow-{args.policy}-{args.duration}s.jsonl"
    output.parent.mkdir(parents=True, exist_ok=True)

    env = ArenaEnv(season="2027", duration=args.duration, compact=True)
    tasks: Counter[str] = Counter()
    steps = 0
    try:
        state = env.reset(seed=args.seed)
        with BridgeClient(config=config) as bridge, output.open("w", encoding="utf-8") as log:
            while True:
                observation = state["observations"]["red"]
                compact = extract(observation)
                decision = bridge.step(compact)
                tasks[(decision.get("task") or {}).get("id", "<idle>")] += 1
                log.write(json.dumps({"time": compact["time"], "decision": decision}, ensure_ascii=False) + "\n")
                steps += 1
                if state.get("terminated") or state.get("truncated"):
                    break
                if compact["time"] >= args.duration:
                    break
                state = env.step({"red": {}, "blue": {}})
    finally:
        env.close()

    print(f"steps={steps} time={compact['time']:.1f}s tasks={dict(tasks)}")
    print(f"log={output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
