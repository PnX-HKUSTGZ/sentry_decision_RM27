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
    "utility.point_weight.enemy_outpost_opposite": (0.0, 2.0),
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
    "enemy_outpost_opposite",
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
    "utility.reposition_penalty": 10.0,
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


def run_one(candidate: str, profile: Path, seed: int, args) -> dict:
    out_dir = args.out_dir / candidate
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
    if args.opponent:
        cmd += ["--opponent", args.opponent]
    try:
        proc = subprocess.run(
            cmd, cwd=str(REPO), capture_output=True, text=True, timeout=args.timeout
        )
    except subprocess.TimeoutExpired:
        return {"candidate": candidate, "seed": seed, "error": "timeout"}
    summary_path = output.with_suffix(".summary.json")
    if proc.returncode != 0 or not summary_path.is_file():
        return {
            "candidate": candidate,
            "seed": seed,
            "error": (proc.stderr or proc.stdout or "no summary")[-2000:],
        }
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["candidate"] = candidate
    return summary


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def aggregate(candidate: str, rows: list[dict]) -> dict:
    ok = [row for row in rows if "error" not in row]
    finals = [row.get("final") or {} for row in ok]
    wins = sum(1 for row in ok if row.get("winner") == "red")
    games = len(ok)
    win_rate = wins / games if games else 0.0
    damage = mean([float(f.get("sentry_damage", 0.0)) for f in finals])
    control = mean([float(f.get("red_control", 0.0)) for f in finals])
    deaths = mean([float(row.get("sentry_deaths", 0.0)) for row in ok])
    enemy_outpost_hp = mean([float(f.get("enemy_outpost_hp", 1000.0)) for f in finals])
    own_outpost_hp = mean([float(f.get("our_outpost_hp", 1000.0)) for f in finals])
    fitness = (
        win_rate
        + 0.15 * clamp01(damage / 5000.0)
        + 0.10 * clamp01(control / 1000.0)
        - 0.15 * clamp01(deaths / 3.0)
        + 0.10 * clamp01((1000.0 - enemy_outpost_hp) / 1000.0)
        - 0.10 * clamp01((1000.0 - own_outpost_hp) / 1000.0)
    )
    return {
        "candidate": candidate,
        "games": games,
        "wins": wins,
        "win_rate": win_rate,
        "mean_damage": damage,
        "mean_control": control,
        "mean_deaths": deaths,
        "mean_enemy_outpost_hp": enemy_outpost_hp,
        "mean_own_outpost_hp": own_outpost_hp,
        "fitness": fitness,
        "errors": [row for row in rows if "error" in row],
    }


def evaluate(candidates: list[tuple[str, Path, dict]], seeds: list[int], args) -> list[dict]:
    jobs = [(cid, profile, seed) for cid, profile, _params in candidates for seed in seeds]
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(run_one, cid, profile, seed, args): (cid, seed)
            for cid, profile, seed in jobs
        }
        for index, future in enumerate(as_completed(futures), 1):
            cid, seed = futures[future]
            try:
                row = future.result()
            except Exception as error:
                row = {"candidate": cid, "seed": seed, "error": repr(error)}
            results.append(row)
            status = row.get("error", row.get("winner"))
            print(f"[{index}/{len(jobs)}] {cid} seed={seed} {status}", flush=True)
    return results


def summarize(candidates: list[tuple[str, Path, dict]], rows: list[dict]) -> list[dict]:
    by_candidate = {cid: [] for cid, _profile, _params in candidates}
    for row in rows:
        by_candidate.setdefault(row["candidate"], []).append(row)
    result = []
    for cid, _profile, params in candidates:
        summary = aggregate(cid, by_candidate.get(cid, []))
        summary["params"] = params
        result.append(summary)
    result.sort(key=lambda item: item["fitness"], reverse=True)
    return result


def write_report(path: Path, args, summaries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    args_dict = {key: (str(value) if isinstance(value, Path) else value) for key, value in vars(args).items()}
    path.write_text(json.dumps({"args": args_dict, "summaries": summaries}, ensure_ascii=False, indent=1), encoding="utf-8")
    md = ["# Utility tuning report", "", f"duration={args.duration}s seeds={args.seeds} opponent={args.opponent}", "", "| rank | candidate | fitness | win | damage | control | deaths | enemy outpost hp |", "| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for index, item in enumerate(summaries, 1):
        md.append(
            f"| {index} | {item['candidate']} | {item['fitness']:.3f} | {item['win_rate']:.1%} | "
            f"{item['mean_damage']:.0f} | {item['mean_control']:.3f} | {item['mean_deaths']:.2f} | "
            f"{item['mean_enemy_outpost_hp']:.0f} |"
        )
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
    parser.add_argument("--opponent", default="gpt61_sol_max_2027")
    parser.add_argument("--teammates", choices=("baseline", "idle"), default="baseline")
    parser.add_argument("--out-dir", type=Path, default=REPO / "arena/records/tune")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-evals", type=int, default=80)
    parser.add_argument("--popsize", type=int, default=12)
    parser.add_argument("--sigma0", type=float, default=0.25)
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    TUNE_POLICIES.mkdir(parents=True, exist_ok=True)

    base = base_params()
    neutral = dict(NEUTRAL)
    neutral_id, neutral_profile = make_profile(neutral, args.duration)
    base_id, base_profile = make_profile(base, args.duration)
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
        summaries = summarize(candidates, rows)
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
        summaries = summarize(candidates, rows)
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
