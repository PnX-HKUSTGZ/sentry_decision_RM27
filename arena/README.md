# Arena-1 内部评估适配层

目标：在 Arena-1 的 RMUC 2027 规则下，只让红方 7 号哨兵由现有 C++ 决策栈控制，
其余 4 台保持 baseline / idle；用于 utility 与 rule-based 的 A/B 评估。

这不是 Arena 参赛适配，不涉及 docker 提交沙箱、GUI 打包或全队协同。

首轮 20-seed A/B 的结果与诊断见 [AB_RESULTS.md](AB_RESULTS.md)。

## 目录

- `bridge/`：不依赖 ROS 的 C++ 决策桥，JSONL stdin/stdout。
- `python/sentry_arena/`：观测提取、桥客户端、执行器、队友 baseline、批量 A/B、地图生成。
- `config/`：Arena 评测参数（预留）。
- `tests/`：P0 契约与回放测试（后续补充）。
- `runtime/`：解包的 Arena 运行时与策略库，**不提交**。
- `records/`：评估日志，**不提交**。

## 运行时

当前固定版本：`v0.8.0-beta.2`（2026-10-29，上游 `main` 的 `e70c1f0`）。

```text
arena/runtime/Arena-1-0.8.0-beta.2-linux-amd64.deb
sha256 201d5e9487f0a90300c1b77fa1994fe5e77c500fd632d6ba4152226cae411b9a
```

解包后的应用在：

```text
arena/runtime/arena-1-0.8.0-beta.2/opt/Arena-1/resources/runtime/app
```

自带 Python 3.12 与 `rmuc-sim`，不需要系统安装 Rust。运行时哈希：

```text
engine_hash 43e14f5ca5c687c95230af7644be750de7e60f2c3509779ce5addb2cef6eb515
rules_hash  d0338c14c310721f7ce1c19864e889a541532f398fabf6975615a1ed7a6c31d6
```

策略库（远程目录，169 个策略，其中 2027 team 模式 22 个）在
`arena/runtime/arena-strategies/strategies/`。当前已验证的 bundled 对手为
`gpt61_sol_max_2027`；其他策略可通过 `strategies sync` 或直接传目录使用。
可作评估 / 调优对手的筛选与分层见 [OPPONENTS.md](OPPONENTS.md)。

## 地图

`config/maps/RMUC27_arena.yaml` 由下列脚本生成：

```bash
python3 arena/python/sentry_arena/calibrate_map.py
```

变换为：

```text
arena_x = our_x + 14.0667
arena_y = 9.2417 - our_y
```

6 个参考点残差 <= 0.64 m；5 个结构点全部落在 Arena 对应 zone 内；
红方哨兵出生点 y=6.15 与 ROS 地图 y=3.1 一致。

## 构建

```bash
cmake -S arena -B arena/build -DCMAKE_BUILD_TYPE=Release
cmake --build arena/build -j
```

## 运行

使用 Arena 自带 Python：

```bash
PY=arena/runtime/arena-1-0.8.0-beta.2/opt/Arena-1/resources/runtime/python/bin/python3
```

30 s 闭环、无对手（红方其余机器人 idle）：

```bash
$PY arena/python/sentry_arena/run.py --duration 30 --seed 42 --policy utility
```

60 s 对战 bundled baseline：

```bash
$PY arena/python/sentry_arena/run.py --duration 60 --seed 42 --policy utility \
  --opponent gpt61_sol_max_2027
```

A/B 批量（20 seeds，rule 与 utility 各 20 局）：

```bash
$PY arena/python/sentry_arena/batch.py --duration 420 \
  --seeds 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 \
  --workers 4 --opponent gpt61_sol_max_2027 --teammates baseline \
  --out-dir arena/records/ab-420
```

输出：

```text
arena/records/ab-420/ab-<policy>-seed<seed>.jsonl
arena/records/ab-420/ab-<policy>-seed<seed>.summary.json
arena/records/ab-420/ab-report.json
arena/records/ab-420/ab-report.md
```

日志默认写入 `arena/records/`，不提交。

## 协议

桥的输入是 `compact obs v1`，由 `obs.py` 从完整 Arena observation 提取：

```text
time / remaining / status
self: x, y, vx, vy, hp, ammo, alive, heat, max_heat, respawn_*
economy: coins, purchased_17, purchased_42
structures: own/enemy base hp, own/enemy outpost hp
our/enemy_outpost_control: own_full / own_temporary / not_owned
zones: own_supply / own_base / own_outpost / enemy_outpost
events: 哨兵本地 ammo_purchase / remote_heal（按 id 去重）
```

桥的输出：

```text
task_state, task{id,phase,detail,metrics}, nav_goal, nav_action
actions[{kind,value,request_id}], posture, emergency
```

时间用 `obs["time"]` 注入 `WorldModel::snapshot(now)` / `TaskRunner::tick(world, now)`，
因此快进、回放和批量评估都是确定性的。

## 已知限制

- Arena 的 17mm 兑换上限是全队共享；`info1` 是哨兵本地累计。适配层用事件维护本地计数，
  并在 `purchased_17 >= 1000` 时饱和到 1000，避免 Resource 无限重试。
- Arena 没有“确认免费复活”；`kFreeResurrect` 映射为等待自然复活，`kInstantResurrect` 才发 `revive=True`。
- 当前 P2 瞄准是简单几何控制器；rule/utility 两臂共用，避免瞄准差异影响 A/B。
- 姿态按 Task 推导（Outpost→attack，Heal/Respawn→defense，Navigate/Scan→move），带 5 s 冷却。
- 队友默认 idle；下一步接 baseline 队友后才能做有意义的对局胜负比较。

## 已完成的冒烟结果

- 30 s 无对手：`Navigate 222 / Outpost 77`，哨兵到达敌方前哨附近并开火。
- 30 s vs `gpt61_sol_max_2027`：`Navigate 185 / Heal 51 / Respawn 63`。
- 60 s vs `gpt61_sol_max_2027`：哨兵死亡后自然复活，回到补给区从 40 HP 回到 342 HP。
