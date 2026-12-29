#!/usr/bin/env python3
# Rate every RMUC 2027 team strategy in the local Arena library against the
# current sentry.  Opponents keep their native lineup (free-battle mode).
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LIBRARY = REPO / "arena/runtime/arena-strategies/strategies"
RUNNER = REPO / "arena/python/sentry_arena/run.py"
RULES = "rmuc-2027-v1.0.0-arena-v1"
# 钻规则空子：派一台机器人在敌方基地卡背面停车，靠“同时控制双方基地卡 +3/s”吃分。
# 这些策略不参与标定与调优（见 arena/OPPONENTS.md）。
EXCLUDED = {
    "deepseek_flash_2027_anchor",
    "dsv41_1017_sentry",
    "dsv41_1017_sentry_dual_arm",
    "dsv41_1017_pair",
    "dsv41_1017_pair_omni",
    "dsv41_1017_pair_s2772",
    "dsv41_1017_heavy",
}


def strategies(filter_text: str | None) -> list[tuple[str, Path, dict]]:
    rows = []
    for manifest in sorted(LIBRARY.glob("*/manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data.get("rules_profile") != RULES or data.get("mode") != "team":
            continue
        key = manifest.parent.name
        if key in EXCLUDED:
            continue
        if filter_text and filter_text not in key:
            continue
        rows.append((key, manifest.parent, data))
    return rows


def run_one(key: str, path: Path, seed: int, args) -> dict:
    out_dir = args.out_dir / key
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / f"seed-{seed}.jsonl"
    command = [sys.executable, str(RUNNER),
               "--duration", str(args.duration), "--seed", str(seed),
               "--opponent", str(path), "--output", str(output)]
    if args.config:
        command += ["--config", str(args.config)]
    try:
        proc = subprocess.run(command, cwd=str(REPO), capture_output=True, text=True,
                              timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return {"opponent": key, "seed": seed, "error": "timeout"}
    summary_path = output.with_suffix(".summary.json")
    if proc.returncode != 0 or not summary_path.is_file():
        tail = (proc.stderr or proc.stdout or "no summary")[-800:]
        return {"opponent": key, "seed": seed, "error": tail}
    row = json.loads(summary_path.read_text(encoding="utf-8"))
    row["opponent"] = key
    return row


def mean(values):
    return statistics.fmean(values) if values else 0.0


def aggregate(key: str, rows: list[dict], manifest: dict) -> dict:
    ok = [row for row in rows if "error" not in row]
    finals = [row.get("final") or {} for row in ok]
    wins = sum(1 for row in ok if row.get("winner") == "red")
    games = len(ok)
    lineup = manifest.get("team_lineup") or {}
    return {
        "opponent": key,
        "sentry_model": lineup.get("7"),
        "games": games,
        "wins": wins,
        "win_rate": wins / games if games else 0.0,
        "control": mean([float(f.get("red_control", 0.0)) for f in finals]),
        "enemy_control": mean([float(f.get("blue_control", 0.0)) for f in finals]),
        "control_diff": mean([float(f.get("red_control", 0.0)) - float(f.get("blue_control", 0.0))
                             for f in finals]),
        "damage": mean([float(f.get("sentry_damage", 0.0)) for f in finals]),
        "kills": mean([float(f.get("sentry_kills", 0.0)) for f in finals]),
        "deaths": mean([float(row.get("sentry_deaths", 0.0)) for row in ok]),
        "enemy_outpost_hp": mean([float(f.get("enemy_outpost_hp", 0.0)) for f in finals]),
        "own_outpost_hp": mean([float(f.get("our_outpost_hp", 0.0)) for f in finals]),
        "outpost_diff": mean([float(f.get("our_outpost_hp", 0.0))
                              for f in finals]) - mean([
                                  float(f.get("enemy_outpost_hp", 0.0)) for f in finals]),
        "errors": [row for row in rows if "error" in row],
    }


def band(item: dict) -> str:
    if item["games"] == 0:
        return "无数据"
    if item["win_rate"] == 1.0:
        return "全面压制（区分度低）"
    if item["win_rate"] == 0.0:
        return "全面落后（区分度低）"
    return "信息带（30-70%）" if 0.3 <= item["win_rate"] <= 0.7 else "信息带边缘"


def write_report(path: Path, args, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"args": {k: str(v) if isinstance(v, Path) else v
                                           for k, v in vars(args).items()},
                                "items": items}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    lines = ["# 2027 team 对手强度标定", "",
             f"duration={args.duration}s seeds={','.join(str(s) for s in args.seeds)} "
             f"games={sum(i['games'] for i in items)}", "",
             "控制差 = 我方控制 − 对方控制（累计控制度）；前哨差 = 我方前哨 − 敌方前哨（正数=我们占优）。",
             "按控制差降序；判定只看胜负，实际选对手还要看控制差与前哨差的绝对值是否接近 0。", "",
             "| 对手 | 蓝 7 | 胜/负 | 控制差 | 前哨差 | 我方控制 | 对方控制 | 伤害 | 击杀 | 阵亡 | 判定 |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
    for item in items:
        lines.append(
            f"| `{item['opponent']}` | {item['sentry_model']} | {item['wins']}/{item['games'] - item['wins']} "
            f"| {item['control_diff']:.1f} | {item['outpost_diff']:+.0f} "
            f"| {item['control']:.0f} | {item['enemy_control']:.0f} "
            f"| {item['damage']:.0f} | {item['kills']:.1f} | {item['deaths']:.2f} | {band(item)} |")
    lines.append("")
    for item in items:
        if item["errors"]:
            lines.append(f"## {item['opponent']} 错误")
            for err in item["errors"]:
                lines.append(f"- seed {err['seed']}: {err['error'][:400]}")
            lines.append("")
    path.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=180)
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--filter", default=None, help="只跑 key 含该子串的对手")
    parser.add_argument("--opponents", default=None, help="逗号分隔的对手 key 列表")
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=REPO / "arena/records/rate")
    parser.add_argument("--report-only", action="store_true",
                        help="不跑比赛，只用已有 summary 重建报告")
    args = parser.parse_args()

    targets = strategies(args.filter)
    if args.opponents:
        wanted = {item.strip() for item in args.opponents.split(",") if item.strip()}
        targets = [item for item in targets if item[0] in wanted]
    if not targets:
        print("没有匹配的对手", file=sys.stderr)
        return 2
    if args.report_only:
        loaded: dict[str, list[dict]] = {}
        for key, _, _ in targets:
            loaded[key] = []
            for summary in sorted((args.out_dir / key).glob("seed-*.summary.json")):
                row = json.loads(summary.read_text(encoding="utf-8"))
                row["opponent"] = key
                loaded[key].append(row)
        items = [aggregate(key, loaded[key], manifest) for key, _, manifest in targets]
        items = [item for item in items if item["games"]]
        items.sort(key=lambda item: item["control_diff"], reverse=True)
        report = args.out_dir / "report"
        write_report(report, args, items)
        print(f"report={report.with_suffix('.md')}（{len(items)} 个对手，{sum(i['games'] for i in items)} 场）")
        return 0

    jobs = [(key, path, seed) for key, path, _ in targets for seed in args.seeds]
    print(f"对手 {len(targets)} 个，比赛 {len(jobs)} 场，workers={args.workers}", flush=True)

    results: dict[str, list[dict]] = {key: [] for key, _, _ in targets}
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_one, key, path, seed, args): (key, seed)
                   for key, path, seed in jobs}
        for future in as_completed(futures):
            key, seed = futures[future]
            try:
                row = future.result()
            except Exception as error:  # noqa: BLE001
                row = {"opponent": key, "seed": seed, "error": repr(error)}
            results[key].append(row)
            done += 1
            status = row.get("error", row.get("winner"))
            print(f"[{done}/{len(jobs)}] {key} seed={seed} {status}", flush=True)

    items = [aggregate(key, results[key], manifest) for key, _, manifest in targets]
    items.sort(key=lambda item: item["control_diff"], reverse=True)
    report = args.out_dir / "report"
    write_report(report, args, items)
    print(f"report={report.with_suffix('.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())