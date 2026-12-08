#!/usr/bin/env python3
# Evaluate a fixed set of already-generated tune candidates at a chosen match duration.
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tools'))
import tune_utility as tu  # noqa: E402


def make_profile(cid: str, duration: int) -> Path:
    policy_path = REPO / 'config/policies/tune' / f'{cid}.yaml'
    policy = yaml.safe_load(policy_path.read_text(encoding='utf-8'))
    policy.setdefault('match', {})['duration_s'] = int(duration)
    policy_out = REPO / 'config/policies/tune' / f'{cid}_d{duration}.yaml'
    policy_out.write_text(yaml.safe_dump(policy, allow_unicode=True, sort_keys=False), encoding='utf-8')
    profile_path = REPO / 'config' / f'profiles_tune_{cid}.yaml'
    profile = yaml.safe_load(profile_path.read_text(encoding='utf-8'))
    profile['strategy_profile'] = f'tune/{cid}_d{duration}'
    profile_out = REPO / 'config' / f'profiles_tune_{cid}_d{duration}.yaml'
    profile_out.write_text(yaml.safe_dump(profile, allow_unicode=True, sort_keys=False), encoding='utf-8')
    return profile_out


def run_one(cid: str, profile: Path, seed: int, args) -> dict:
    out_dir = args.out_dir / cid
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / f'seed-{seed}.jsonl'
    cmd = [
        sys.executable,
        str(REPO / 'arena/python/sentry_arena/run.py'),
        '--duration', str(args.duration),
        '--seed', str(seed),
        '--policy', 'utility',
        '--teammates', args.teammates,
        '--config', str(profile),
        '--output', str(output),
    ]
    if args.opponent:
        cmd += ['--opponent', args.opponent]
    try:
        proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        return {'candidate': cid, 'seed': seed, 'error': 'timeout'}
    summary_path = output.with_suffix('.summary.json')
    if proc.returncode != 0 or not summary_path.is_file():
        return {'candidate': cid, 'seed': seed, 'error': (proc.stderr or proc.stdout or 'no summary')[-2000:]}
    row = json.loads(summary_path.read_text(encoding='utf-8'))
    row['candidate'] = cid
    row['seed'] = seed
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidates', nargs='+', required=True)
    parser.add_argument('--seeds', type=int, nargs='+', default=[1, 2, 3, 4, 5, 6])
    parser.add_argument('--duration', type=int, default=420)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--opponent', default='')
    parser.add_argument('--teammates', choices=('baseline', 'idle'), default='baseline')
    parser.add_argument('--out-dir', type=Path, default=REPO / 'arena/records/validate')
    parser.add_argument('--timeout', type=int, default=600)
    args = parser.parse_args()

    profiles = {cid: make_profile(cid, args.duration) for cid in args.candidates}
    jobs = [(cid, seed) for cid in args.candidates for seed in args.seeds]
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_one, cid, profiles[cid], seed, args): (cid, seed) for cid, seed in jobs}
        for index, future in enumerate(as_completed(futures), 1):
            cid, seed = futures[future]
            try:
                row = future.result()
            except Exception as error:
                row = {'candidate': cid, 'seed': seed, 'error': repr(error)}
            results.append(row)
            status = row.get('error', row.get('winner'))
            print(f'[{index}/{len(jobs)}] {cid} seed={seed} {status}', flush=True)

    summaries = [tu.aggregate(cid, [r for r in results if r.get('candidate') == cid]) for cid in args.candidates]
    summaries.sort(key=lambda item: item['fitness'], reverse=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / 'validation-report.json').write_text(
        json.dumps({'args': vars(args) | {'out_dir': str(args.out_dir)}, 'summaries': summaries}, ensure_ascii=False, indent=2, default=str) + '\n',
        encoding='utf-8',
    )
    markdown = ['# Fixed-candidate validation report', '', f'duration={args.duration}s seeds={args.seeds}', '',
                '| rank | candidate | fitness | win | damage | control | deaths | enemy outpost hp |',
                '| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |']
    for index, item in enumerate(summaries, 1):
        markdown.append(
            f"| {index} | {item['candidate']} | {item['fitness']:.3f} | {item['win_rate']:.1%} | "
            f"{item['mean_damage']:.0f} | {item['mean_control']:.3f} | {item['mean_deaths']:.2f} | "
            f"{item['mean_enemy_outpost_hp']:.0f} |"
        )
    (args.out_dir / 'validation-report.md').write_text('\n'.join(markdown) + '\n', encoding='utf-8')
    print(f'report={args.out_dir / "validation-report.json"}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
