#!/usr/bin/env python3
# Closed-loop Arena run: the red sentry is driven by the decision bridge.
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
# Match the GUI submission lineup: 2773 is the folding sentry used by the tunnel route.
DEFAULT_LINEUP = {1: 2711, 3: 2731, 4: 2732, 6: 2761, 7: 2773}
# GUI matches use these half-angles; the shipped default is 0.3 deg, which made
# headless evaluation unrealistically accurate.  Keep the GUI values here so
# tuning and the 3D replay agree.
DEFAULT_BATTLE_SETTINGS = {
    "projectile_spread_half_angle_deg.17mm": 1.2,
    "projectile_spread_half_angle_deg.42mm": 0.9,
}
# 队友（1/3/4/6）用规则书基线：重型会去资源岛取件并做 1-4 级装配。
# gpt61_sol_max 的基线把重型锚在己方基地，整场不做经济，评估时会被压着打。
DEFAULT_BASELINE = (REPO / "arena/runtime/arena-strategies/strategies"
                    / "claude_opus55_xhigh_2027_team/strategy.py")
sys.path.insert(0, str(REPO / "arena/python"))

from sentry_arena.bridge_client import BridgeClient  # noqa: E402
from sentry_arena.executor import Executor  # noqa: E402
from sentry_arena.obs import extract  # noqa: E402
from sentry_arena.teammates import TeammatePolicy  # noqa: E402


def find_arena_app() -> Path:
    matches = sorted((REPO / "arena/runtime").glob("*/opt/Arena-1/resources/runtime/app"))
    if not matches:
        raise SystemExit("Arena runtime not found; extract the deb under arena/runtime/")
    return matches[-1]


def opponent_deployments(path: Path) -> list[dict]:
    # Free-battle lineups: keep the opponent's own chassis choices so its
    # strategy sees the model it was written for.  Rewriting 2772/2771 to
    # 2773 silently disables their leg / gimbal branches.
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("mode") != "team":
        raise SystemExit(f"Opponent must be team mode, got {manifest.get('mode')!r}")
    return [{"slot": int(slot), "model": int(model)}
            for slot, model in manifest["team_lineup"].items()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--policy", choices=("rule", "utility"), default="utility")
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--start-delay", type=float, default=3.0,
                        help="hold the sentry for this many seconds to clear the spawn pack")
    parser.add_argument("--opponent", default=None, help="saved Arena strategy key")
    parser.add_argument("--teammates", choices=("baseline", "idle"), default="baseline")
    parser.add_argument("--baseline", type=Path, help="teammate strategy.py path")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--replay", type=Path, help="write an Arena replay JSON for the 3D player")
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
    blue_lineup = None
    if args.opponent:
        from rmuc_arena.catalog import resolve_strategy  # noqa: E402
        opponent_path = Path(resolve_strategy(args.opponent))
        opponent = str(opponent_path)
        blue_lineup = opponent_deployments(opponent_path)

    if blue_lineup is not None:
        env = ArenaEnv(season="2027", duration=args.duration,
                       lineups={"red": [{"slot": slot, "model": model}
                                        for slot, model in DEFAULT_LINEUP.items()],
                                "blue": blue_lineup},
                       compact=True, record=bool(args.replay),
                       battle_settings=DEFAULT_BATTLE_SETTINGS,
                       opponent=opponent, sandbox="trusted-local")
    else:
        env = ArenaEnv(season="2027", duration=args.duration, team_lineup=DEFAULT_LINEUP,
                       compact=True, record=bool(args.replay),
                       battle_settings=DEFAULT_BATTLE_SETTINGS,
                       opponent=None, sandbox="trusted-local")
    executor = Executor(sdk, speed=args.speed, start_delay=args.start_delay)
    teammates = None
    if args.teammates == "baseline":
        baseline = Path(args.baseline) if args.baseline else DEFAULT_BASELINE
        if not baseline.is_file():
            baseline = app / "examples/gpt61_sol_max_2027/strategy.py"
        teammates = TeammatePolicy(sdk, Path(baseline))
        executor.drive_fn = teammates.module.drive
    tasks: Counter[str] = Counter()
    steps = 0
    final = None
    sentry_deaths = 0
    was_alive = True
    last_compact = None
    last_obs = None
    metadata = {}
    try:
        state = env.reset(seed=args.seed)
        metadata = dict(env.metadata)
        arena = state["observations"]["red"].get("arena")
        nav = {"reached": False, "failed": False}
        with BridgeClient(config=config, match_duration=args.duration) as bridge, \
                output.open("w", encoding="utf-8") as log:
            while True:
                obs = state["observations"]["red"]
                if arena is not None:
                    obs["arena"] = arena
                compact = extract(obs)
                last_compact = compact
                last_obs = obs
                decision = bridge.step(compact, nav=nav)
                red_actions = teammates.act(obs) if teammates is not None else {}
                baseline_sentry = red_actions.pop("7", None) if teammates is not None else None
                action, nav = executor.act(obs, decision, baseline_action=baseline_sentry)
                red_actions["7"] = action
                tasks[(decision.get("task") or {}).get("id", "<idle>")] += 1
                sentry = next(robot for robot in obs["robots"] if robot["slot"] == 7)
                if was_alive and not sentry["alive"]:
                    sentry_deaths += 1
                was_alive = sentry["alive"]
                log.write(json.dumps({
                    "time": compact["time"],
                    "sentry": {"x": sentry["x"], "y": sentry["y"], "hp": sentry["hp"],
                               "ammo": sentry["ammo"], "alive": sentry["alive"],
                               "damage": sentry.get("damage", 0), "kills": sentry.get("kills", 0)},
                    "teams": {"red_control": obs["teams"]["red"]["control"],
                              "blue_control": obs["teams"]["blue"]["control"],
                              "red_base_hp": obs["bases"]["red"]["hp"],
                              "blue_base_hp": obs["bases"]["blue"]["hp"]},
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
                state = env.step({"red": red_actions, "blue": {}})
    finally:
        if args.replay:
            try:
                env.save_replay(args.replay)
            except Exception as error:  # noqa: BLE001 - replay is diagnostic only
                print(f"replay save failed: {error}", file=sys.stderr)
        env.close()

    info = (final or {}).get("info", {})
    summary = {
        "policy": args.policy,
        "seed": args.seed,
        "duration": args.duration,
        "opponent": args.opponent,
        "teammates": args.teammates,
        "steps": steps,
        "time": last_compact["time"] if last_compact else 0.0,
        "winner": info.get("winner"),
        "reason": info.get("reason"),
        "rules_hash": metadata.get("rules_hash"),
        "engine_hash": metadata.get("engine_hash"),
        "lineup": metadata.get("team_lineup"),
        "lineups": metadata.get("lineups"),
        "sentry_deaths": sentry_deaths,
        "tasks": dict(tasks),
        "final": None if last_obs is None else {
            "sentry_hp": next(r for r in last_obs["robots"] if r["slot"] == 7)["hp"],
            "sentry_damage": next(r for r in last_obs["robots"] if r["slot"] == 7).get("damage", 0),
            "sentry_kills": next(r for r in last_obs["robots"] if r["slot"] == 7).get("kills", 0),
            "red_control": last_obs["teams"]["red"]["control"],
            "blue_control": last_obs["teams"]["blue"]["control"],
            "red_base_hp": last_obs["bases"]["red"]["hp"],
            "blue_base_hp": last_obs["bases"]["blue"]["hp"],
            "our_outpost_hp": last_obs["outposts"]["red"]["hp"],
            "enemy_outpost_hp": last_obs["outposts"]["blue"]["hp"],
        },
    }
    summary_path = output.with_suffix(".summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"steps={steps} time={summary['time']:.1f}s tasks={dict(tasks)} deaths={sentry_deaths}")
    print(f"winner={info.get('winner')} reason={info.get('reason')}")
    print(f"log={output}")
    print(f"summary={summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
