#!/usr/bin/env python3
# Utility policy tuning harness: generate policy profiles, run Arena matches,
# aggregate metrics, and optionally drive CMA-ES over the parameter bounds.
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / "arena/python/sentry_arena/run.py"
BASE_POLICY = REPO / "config/policies/rmuc27_utility.yaml"
BASE_PROFILE = REPO / "config/profiles_arena_utility.yaml"
TUNE_POLICIES = REPO / "config/policies/tune"

# Continuous bounds. Keys are dotted PolicyConfig paths.
PARAMS = {
    "utility.advantage_prior": (0.0, 0.60),
    "utility.advantage_control_weight": (0.0, 0.40),
    "utility.outpost_early_penalty": (0.0, 6.0),
    "utility.outpost_calm_bonus": (0.0, 2.0),
    "utility.outpost_low_hp_bonus": (0.0, 3.0),
    "utility.point_weight.enemy_outpost_side": (0.0, 2.0),
    "utility.point_weight.enemy_outpost_front": (0.0, 1.5),
    "utility.point_weight.own_outpost_buff": (-1.5, 0.0),
    "utility.point_weight.own_outpost_side": (-1.5, 0.0),
}

POINT_KEYS = (
    "own_base_supply",
    "own_outpost_buff",
    "own_outpost_side",
    "own_outpost_opposite",
    "own_outpost_front",
    "enemy_outpost_buff",
    "enemy_outpost_side",
    "enemy_outpost_front",
)

# Neutral baseline: explicitly disable every added term, not just the tuned subset.
NEUTRAL = {key: 0.0 for key in PARAMS}
NEUTRAL.update({
    "utility.outpost_attack_after_s": 0.0,
    "utility.advantage_base_weight": 0.0,
    "utility.advantage_outpost_weight": 0.0,
    "utility.advantage_control_weight": 0.0,
    "utility.outpost_low_hp_bonus": 0.0,
    "utility.outpost_calm_bonus": 0.0,
    "utility.outpost_early_penalty": 0.0,
    **{f"utility.point_weight.{key}": 0.0 for key in POINT_KEYS},
})


def set_dotted(root: dict, key: str, value: float) -> None:
    node = root
    parts = key.split(".")
    for part in parts[:-1]:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[parts[-1]] = value


def get_dotted(root: dict, key: str, default: float = 0.0) -> float:
    node = root
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    try:
        return float(node)
    except (TypeError, ValueError):
        return default


def load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(value, handle, allow_unicode=True, sort_keys=False)


def candidate_id(params: dict[str, float]) -> str:
    payload = json.dumps(params, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:10]


def base_params() -> dict[str, float]:
    policy = load_yaml(BASE_POLICY)
    return {key: get_dotted(policy, key) for key in PARAMS}


def make_profile(params: dict[str, float], duration: int | None = None) -> tuple[str, Path]:
    cid = candidate_id(params)
    policy = load_yaml(BASE_POLICY)
    for key, value in params.items():
        set_dotted(policy, key, float(value))
    if duration is not None:
        policy.setdefault("match", {})["duration_s"] = int(duration)
    policy_path = TUNE_POLICIES / f"{cid}.yaml"
    write_yaml(policy_path, policy)
    profile = load_yaml(BASE_PROFILE)
    profile["strategy_profile"] = f"tune/{cid}"
    profile_path = REPO / "config" / f"profiles_tune_{cid}.yaml"
    write_yaml(profile_path, profile)
    return cid, profile_path


def sample_params(rng: random.Random) -> dict[str, float]:
    return {key: rng.uniform(low, high) for key, (low, high) in PARAMS.items()}


def params_to_vector(params: dict[str, float]) -> list[float]:
    return [
        (params[key] - PARAMS[key][0]) / (PARAMS[key][1] - PARAMS[key][0])
        for key in PARAMS
    ]


def vector_to_params(vector: list[float]) -> dict[str, float]:
    result = {}
    for key, value in zip(PARAMS, vector):
        low, high = PARAMS[key]
        result[key] = low + max(0.0, min(1.0, float(value))) * (high - low)
    return result


def opponent_key(value: str | None) -> str:
    if not value:
        return "default"
    return Path(value).name or value


def run_one(candidate: str, profile: Path, seed: int, opponent: str | None, args) -> dict:
    key = opponent_key(opponent)
    out_dir = args.out_dir / candidate / key
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / f"seed-{seed}.jsonl"
    cmd = [
        sys.executable,
        str(RUNNER),
        "--duration", str(args.duration),
        "--seed", str(seed),
        "--policy", "utility",
        "--teammates", args.teammates,
        "--config", str(profile),
        "--output", str(output),
    ]
    if opponent:
        cmd += ["--opponent", opponent]
    try:
        proc = subprocess.run(
            cmd, cwd=str(REPO), capture_output=True, text=True, timeout=args.timeout
        )
    except subprocess.TimeoutExpired:
        return {"candidate": candidate, "seed": seed, "opponent_key": key, "error": "timeout"}
    summary_path = output.with_suffix(".summary.json")
    if proc.returncode != 0 or not summary_path.is_file():
        return {
            "candidate": candidate,
            "seed": seed,
            "opponent_key": key,
            "error": (proc.stderr or proc.stdout or "no summary")[-2000:],
        }
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["candidate"] = candidate
    summary["opponent_key"] = key
    return summary


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def game_metrics(row: dict) -> dict:
    final = row.get("final") or {}
    red = float(final.get("red_control", 0.0))
    blue = float(final.get("blue_control", 0.0))
    return {
        "red": red,
        "blue": blue,
        "margin": red - blue,
        "damage": float(final.get("sentry_damage", 0.0)),
        "deaths": float(row.get("sentry_deaths", 0.0)),
        "win": row.get("winner") == "red",
        "own_op": float(final.get("our_outpost_hp", 0.0)),
        "enemy_op": float(final.get("enemy_outpost_hp", 0.0)),
    }


def score_group(metrics: list[dict], fitness: str, margin_scale: float = 200.0) -> float:
    if not metrics:
        return 0.0
    win = sum(1 for m in metrics if m["win"]) / len(metrics)
    damage = mean([m["damage"] for m in metrics])
    deaths = mean([m["deaths"] for m in metrics])
    if fitness == "margin":
        # 控制差是主信号；tanh 让强对手也有梯度，弱对手不过度放大。
        margin = mean([m["margin"] for m in metrics])
        return (
            0.50 * math.tanh(margin / max(50.0, margin_scale))
            + 0.30 * win
            + 0.10 * math.tanh((damage - 3000.0) / 2000.0)
            - 0.10 * clamp01(deaths / 2.0)
        )
    control = mean([m["red"] for m in metrics])
    enemy_op = mean([m["enemy_op"] for m in metrics])
    own_op = mean([m["own_op"] for m in metrics])
    return (
        win
        + 0.15 * clamp01(damage / 5000.0)
        + 0.10 * clamp01(control / 1000.0)
        - 0.15 * clamp01(deaths / 3.0)
        + 0.10 * clamp01((1000.0 - enemy_op) / 1000.0)
        - 0.10 * clamp01((1000.0 - own_op) / 1000.0)
    )


def aggregate(candidate: str, rows: list[dict], fitness: str = "margin",
              margin_scale: float = 200.0) -> dict:
    ok = [row for row in rows if "error" not in row]
    by_opponent: dict[str, list[dict]] = {}
    for row in ok:
        by_opponent.setdefault(row.get("opponent_key", "default"), []).append(game_metrics(row))
    per_opponent = {}
    for name, metrics in by_opponent.items():
        per_opponent[name] = {
            "games": len(metrics),
            "wins": sum(1 for m in metrics if m["win"]),
            "win_rate": sum(1 for m in metrics if m["win"]) / len(metrics),
            "margin": mean([m["margin"] for m in metrics]),
            "damage": mean([m["damage"] for m in metrics]),
            "deaths": mean([m["deaths"] for m in metrics]),
            "score": score_group(metrics, fitness, margin_scale),
        }
    all_metrics = [m for metrics in by_opponent.values() for m in metrics]
    per_seed = []
    for row in ok:
        metrics = game_metrics(row)
        per_seed.append({
            "opponent": row.get("opponent_key", "default"),
            "seed": row.get("seed"),
            "score": score_group([metrics], fitness, margin_scale),
        })
    value = mean([item["score"] for item in per_opponent.values()]) if per_opponent else 0.0
    return {
        "candidate": candidate,
        "games": len(ok),
        "wins": sum(1 for m in all_metrics if m["win"]),
        "win_rate": sum(1 for m in all_metrics if m["win"]) / len(all_metrics) if all_metrics else 0.0,
        "mean_damage": mean([m["damage"] for m in all_metrics]),
        "mean_control": mean([m["red"] for m in all_metrics]),
        "mean_margin": mean([m["margin"] for m in all_metrics]),
        "mean_deaths": mean([m["deaths"] for m in all_metrics]),
        "mean_enemy_outpost_hp": mean([m["enemy_op"] for m in all_metrics]),
        "mean_own_outpost_hp": mean([m["own_op"] for m in all_metrics]),
        "fitness": value,
        "per_opponent": per_opponent,
        "per_seed": per_seed,
        "errors": [row for row in rows if "error" in row],
    }


def evaluate(candidates: list[tuple[str, Path, dict]], seeds: list[int], args) -> list[dict]:
    opponents = getattr(args, "opponent_list", [None])
    jobs = [
        (cid, profile, seed, opponent)
        for cid, profile, _params in candidates
        for opponent in opponents
        for seed in seeds
    ]
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(run_one, cid, profile, seed, opponent, args): (cid, seed, opponent)
            for cid, profile, seed, opponent in jobs
        }
        for index, future in enumerate(as_completed(futures), 1):
            cid, seed, opponent = futures[future]
            try:
                row = future.result()
            except Exception as error:
                row = {"candidate": cid, "seed": seed, "opponent_key": opponent_key(opponent),
                       "error": repr(error)}
            results.append(row)
            status = row.get("error", row.get("winner"))
            print(f"[{index}/{len(jobs)}] {cid} {opponent_key(opponent)} seed={seed} {status}", flush=True)
    return results


def summarize(candidates: list[tuple[str, Path, dict]], rows: list[dict], fitness: str,
              margin_scale: float = 200.0, paired_base: bool = False,
              base_id: str | None = None) -> list[dict]:
    by_candidate: dict[str, list[dict]] = {cid: [] for cid, _profile, _params in candidates}
    for row in rows:
        by_candidate.setdefault(row["candidate"], []).append(row)
    result = []
    for cid, _profile, params in candidates:
        summary = aggregate(cid, by_candidate.get(cid, []), fitness, margin_scale)
        summary["params"] = params
        result.append(summary)
    if paired_base and base_id:
        base = next((item for item in result if item["candidate"] == base_id), None)
        if base is not None:
            reference = {(row["opponent"], row["seed"]): row["score"] for row in base["per_seed"]}
            for item in result:
                deltas = [
                    row["score"] - reference.get((row["opponent"], row["seed"]), row["score"])
                    for row in item["per_seed"]
                ]
                item["fitness_delta"] = mean(deltas)
    key = "fitness_delta" if (paired_base and base_id) else "fitness"
    result.sort(key=lambda item: item.get(key, item["fitness"]), reverse=True)
    return result


def write_report(path: Path, args, summaries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    args_dict = {key: (str(value) if isinstance(value, Path) else value) for key, value in vars(args).items()}
    path.write_text(json.dumps({"args": args_dict, "summaries": summaries}, ensure_ascii=False, indent=1), encoding="utf-8")
    md = [
        "# Utility tuning report",
        "",
        f"duration={args.duration}s seeds={args.seeds} opponents={getattr(args, 'opponent_list', [None])} fitness={getattr(args, 'fitness', 'margin')}",
        "",
        "| rank | candidate | fitness | win | margin | damage | deaths | enemy outpost hp |",
        "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    paired = any("fitness_delta" in item for item in summaries)
    if paired:
        md[4] = "| rank | candidate | Δfitness | fitness | win | margin | damage | deaths | enemy outpost hp |"
        md[5] = "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    for index, item in enumerate(summaries, 1):
        delta = f" | {item['fitness_delta']:+.3f}" if paired else ""
        md.append(
            f"| {index} | {item['candidate']}{delta} | {item['fitness']:.3f} | {item['win_rate']:.1%} | "
            f"{item['mean_margin']:.0f} | {item['mean_damage']:.0f} | {item['mean_deaths']:.2f} | "
            f"{item['mean_enemy_outpost_hp']:.0f} |"
        )
    md.append("")
    if summaries and summaries[0].get("per_opponent"):
        md.append("## 分对手")
        md.append("")
        md.append("| candidate | " + " | ".join(summaries[0]["per_opponent"]) + " |")
        md.append("| --- | " + " | ".join("---:" for _ in summaries[0]["per_opponent"]) + " |")
        for item in summaries:
            cells = [f"{item['per_opponent'][name]['score']:.2f} ({item['per_opponent'][name]['margin']:+.0f})" for name in summaries[0]["per_opponent"]]
            md.append("| " + item["candidate"] + " | " + " | ".join(cells) + " |")
        md.append("")
    for item in summaries[:5]:
        md.append(f"## {item['candidate']}")
        md.append("```json")
        md.append(json.dumps(item["params"], ensure_ascii=False, indent=1))
        md.append("```")
    path.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("pilot", "search"), default="pilot")
    parser.add_argument("--optimizer", choices=("random", "cma"), default="random")
    parser.add_argument("--candidates", type=int, default=12)
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--duration", type=int, default=240)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--opponent", default=None, help="单个对手（兼容旧用法）")
    parser.add_argument("--opponents", default=None, help="逗号分隔的对手目录/键")
    parser.add_argument("--fitness", choices=("margin", "v1"), default="margin")
    parser.add_argument("--margin-scale", type=float, default=200.0)
    parser.add_argument("--paired-base", action="store_true",
                        help="用同一 seed 的 base 结果做配对差评分")
    parser.add_argument("--params-file", type=Path, default=None,
                        help="JSON 列表，直接评估给定参数向量（确认/复核用）")
    parser.add_argument("--teammates", choices=("baseline", "idle"), default="baseline")
    parser.add_argument("--out-dir", type=Path, default=REPO / "arena/records/tune")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-evals", type=int, default=80)
    parser.add_argument("--popsize", type=int, default=12)
    parser.add_argument("--sigma0", type=float, default=0.25)
    args = parser.parse_args()
    if args.opponents:
        args.opponent_list = [item.strip() for item in args.opponents.split(",") if item.strip()]
    else:
        args.opponent_list = [args.opponent] if args.opponent else [None]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    TUNE_POLICIES.mkdir(parents=True, exist_ok=True)

    base = base_params()
    neutral = dict(NEUTRAL)
    neutral_id, neutral_profile = make_profile(neutral, args.duration)
    base_id, base_profile = make_profile(base, args.duration)

    if args.params_file:
        entries = json.loads(args.params_file.read_text(encoding="utf-8"))
        candidates = []
        for entry in entries:
            params = entry.get("params", entry) if isinstance(entry, dict) else entry
            params = {str(key): float(value) for key, value in params.items()}
            cid, profile = make_profile(params, args.duration)
            candidates.append((cid, profile, params))
        base_id = candidate_id(base)
        if base_id not in {item[0] for item in candidates}:
            print("warning: base 不在候选里，配对差会退化为绝对分", file=sys.stderr)
        rows = evaluate(candidates, args.seeds, args)
        summaries = summarize(candidates, rows, args.fitness, args.margin_scale,
                              args.paired_base, base_id)
        write_report(args.out_dir / "confirm-report.json", args, summaries)
        print(f"report={args.out_dir / 'confirm-report.json'}")
        return 0
    candidates: list[tuple[str, Path, dict]] = []
    candidates.append((neutral_id, neutral_profile, neutral))
    candidates.append((base_id, base_profile, base))

    if args.mode == "pilot":
        rng = random.Random(args.seed)
        for _ in range(max(0, args.candidates - 2)):
            params = sample_params(rng)
            cid, profile = make_profile(params, args.duration)
            candidates.append((cid, profile, params))
        rows = evaluate(candidates, args.seeds, args)
        summaries = summarize(candidates, rows, args.fitness, args.margin_scale,
                             args.paired_base, base_id)
        write_report(args.out_dir / "pilot-report.json", args, summaries)
        print(f"report={args.out_dir / 'pilot-report.json'}")
        return 0

    if args.optimizer == "random":
        rng = random.Random(args.seed)
        for _ in range(max(1, args.candidates)):
            params = sample_params(rng)
            cid, profile = make_profile(params, args.duration)
            candidates.append((cid, profile, params))
        rows = evaluate(candidates, args.seeds, args)
        summaries = summarize(candidates, rows, args.fitness, args.margin_scale,
                             args.paired_base, base_id)
        write_report(args.out_dir / "random-report.json", args, summaries)
        print(f"report={args.out_dir / 'random-report.json'}")
        return 0

    try:
        import cma  # type: ignore
    except ImportError:
        print("CMA-ES requested but `cma` is not installed; pip install cma", file=sys.stderr)
        return 2

    x0 = params_to_vector(base)
    es = cma.CMAEvolutionStrategy(
        x0,
        args.sigma0,
        {"bounds": [0.0, 1.0], "popsize": args.popsize, "seed": args.seed, "verbose": -9},
    )
    # Keep a cache: the same candidate can be sampled twice.
    cache: dict[str, dict] = {}
    all_rows: list[dict] = []
    evaluated = 0
    while not es.stop() and evaluated < args.max_evals:
        vectors = es.ask()
        batch: list[tuple[str, Path, dict]] = []
        for vector in vectors:
            params = vector_to_params(list(vector))
            cid, profile = make_profile(params, args.duration)
            batch.append((cid, profile, params))
        rows = evaluate(batch, args.seeds, args)
        all_rows.extend(rows)
        values = []
        for cid, _profile, params in batch:
            summary = aggregate(cid, [row for row in rows if row["candidate"] == cid])
            summary["params"] = params
            cache[cid] = summary
            values.append(-summary["fitness"])  # CMA-ES minimizes
        evaluated += len(batch)
        es.tell(vectors, values)
        print(f"generation evaluated={evaluated} best={max(v['fitness'] for v in cache.values()):.3f}", flush=True)

    summaries = sorted(cache.values(), key=lambda item: item["fitness"], reverse=True)
    write_report(args.out_dir / "cma-report.json", args, summaries)
    print(f"report={args.out_dir / 'cma-report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
