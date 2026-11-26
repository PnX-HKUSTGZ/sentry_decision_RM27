#!/usr/bin/env python3
# Batch A/B runner for the Arena sentry adapter.
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RUNNER = REPO / "arena/python/sentry_arena/run.py"


def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else 0.0


def aggregate(policy, rows):
    steps = sum(row["steps"] for row in rows)
    tasks = Counter()
    for row in rows:
        tasks.update(row.get("tasks") or {})
    wins = sum(1 for row in rows if row.get("winner") == "red")
    losses = sum(1 for row in rows if row.get("winner") == "blue")
    draws = sum(1 for row in rows if row.get("winner") not in ("red", "blue"))
    return {
        "policy": policy,
        "games": len(rows),
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "mean_deaths": mean([row.get("sentry_deaths", 0) for row in rows]),
        "mean_damage": mean([(row.get("final") or {}).get("sentry_damage", 0) for row in rows]),
        "mean_kills": mean([(row.get("final") or {}).get("sentry_kills", 0) for row in rows]),
        "mean_red_control": mean([(row.get("final") or {}).get("red_control", 0) for row in rows]),
        "mean_blue_control": mean([(row.get("final") or {}).get("blue_control", 0) for row in rows]),
        "steps": steps,
        "task_share": {name: (count / steps if steps else 0.0) for name, count in tasks.items()},
        "task_ticks": dict(tasks),
    }


def run_one(policy, seed, args):
    output = args.out_dir / f"ab-{policy}-seed{seed}.jsonl"
    cmd = [
        sys.executable, str(RUNNER),
        "--duration", str(args.duration),
        "--seed", str(seed),
        "--policy", policy,
        "--teammates", args.teammates,
        "--output", str(output),
    ]
    if args.opponent:
        cmd += ["--opponent", args.opponent]
    proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True)
    summary_path = output.with_suffix(".summary.json")
    if proc.returncode != 0 or not summary_path.is_file():
        return {"policy": policy, "seed": seed, "error": proc.stderr[-2000:] or proc.stdout[-2000:]}
    return json.loads(summary_path.read_text(encoding="utf-8"))


def write_report(args, summaries, errors):
    by_policy = {policy: [row for row in summaries if row["policy"] == policy] for policy in args.policies}
    aggregates = {policy: aggregate(policy, rows) for policy, rows in by_policy.items()}

    report = {
        "format": "sentry-arena-ab-v1",
        "duration": args.duration,
        "seeds": args.seeds,
        "opponent": args.opponent,
        "teammates": args.teammates,
        "aggregates": aggregates,
        "games": summaries,
        "errors": errors,
    }
    report_path = args.out_dir / "ab-report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    lines = [
        "# Arena 哨兵 A/B 报告",
        "",
        f"- duration: {args.duration}s",
        f"- seeds: {args.seeds[0]}..{args.seeds[-1]}",
        f"- opponent: {args.opponent or 'idle'}",
        f"- teammates: {args.teammates}",
        "",
        "| policy | games | W/L/D | deaths/game | damage | kills | red control | blue control |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for policy in args.policies:
        a = aggregates[policy]
        lines.append(
            f"| {policy} | {a['games']} | {a['wins']}/{a['losses']}/{a['draws']} | "
            f"{a['mean_deaths']:.2f} | {a['mean_damage']:.0f} | {a['mean_kills']:.1f} | "
            f"{a['mean_red_control']:.3f} | {a['mean_blue_control']:.3f} |"
        )
    lines += ["", "## Task time share", "", "| policy | Navigate | Scan | Outpost | Heal | Resource | Respawn |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    names = ("Navigate", "Scan", "Outpost", "Heal", "Resource", "Respawn")
    for policy in args.policies:
        share = aggregates[policy]["task_share"]
        lines.append("| " + policy + " | " + " | ".join(f"{share.get(name, 0.0):.1%}" for name in names) + " |")
    lines += ["", "## Paired outcomes", "", "| seed | rule | utility | rule deaths | utility deaths |", "| ---: | --- | --- | ---: | ---: |"]
    by_key = {(row["policy"], row["seed"]): row for row in summaries}
    for seed in args.seeds:
        rule = by_key.get(("rule", seed), {})
        utility = by_key.get(("utility", seed), {})
        lines.append(
            f"| {seed} | {rule.get('winner')} | {utility.get('winner')} | "
            f"{rule.get('sentry_deaths', '-')} | {utility.get('sentry_deaths', '-')} |"
        )
    if errors:
        lines += ["", "## Errors", ""] + [f"- {e}" for e in errors]
    (args.out_dir / "ab-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return report_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=420)
    parser.add_argument("--seeds", type=int, nargs="+", default=list(range(1, 21)))
    parser.add_argument("--policies", nargs="+", choices=("rule", "utility"), default=["rule", "utility"])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--opponent", default="gpt61_sol_max_2027")
    parser.add_argument("--teammates", choices=("baseline", "idle"), default="baseline")
    parser.add_argument("--out-dir", type=Path, default=REPO / "arena/records/ab")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    jobs = [(policy, seed) for policy in args.policies for seed in args.seeds]
    summaries, errors = [], []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_one, policy, seed, args): (policy, seed) for policy, seed in jobs}
        for index, future in enumerate(as_completed(futures), 1):
            policy, seed = futures[future]
            try:
                row = future.result()
            except Exception as error:
                errors.append(f"{policy} seed {seed}: {error}")
                print(f"[{index}/{len(jobs)}] {policy} seed {seed} ERROR {error}", flush=True)
                continue
            if "error" in row:
                errors.append(f"{policy} seed {seed}: {row['error']}")
                print(f"[{index}/{len(jobs)}] {policy} seed {seed} ERROR", flush=True)
            else:
                summaries.append(row)
                print(
                    f"[{index}/{len(jobs)}] {policy} seed {seed} "
                    f"winner={row.get('winner')} deaths={row.get('sentry_deaths')}",
                    flush=True,
                )

    report_path = write_report(args, summaries, errors)
    print(f"summary={report_path}")
    if errors:
        print(f"errors={len(errors)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
