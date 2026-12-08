# Arena 对手与调优候选

Arena-1 的在线策略库（`https://github.com/RM-Arena/Arena-Strategies`）目前收录 169 个策略，
本文件记录其中可作为 RMUC 2027 评估 / 自动调优对手的条目，以及本地落地方式。

## 版本

- catalog：`d91ddfa67455e2a4112dde6970f3f8b7f4af335aa42fd7f4df15a65b11715ed8`（`count=169`）
- 本地已解包：`arena/runtime/arena-strategies/strategies/`（与 catalog 同一份 zip）
- 规则过滤：`rmuc-2027-v1.0.0-arena-v1`，`mode=team`

## 统计

| 维度 | 数量 |
| --- | ---: |
| 全部策略 | 169 |
| 2027 规则 | 96 |
| 2027 team 模式 | 22 |
| 2027 adaptive（单机练习） | 72 |
| 2027 squad / distributed | 1 / 1 |
| 2026 规则（不可用于 2027 评估） | 73 |

## 2027 team 模式全表

风格分来自各策略的 `showcase.json`（A 进攻 / D 防守 / O 目标 / T 协同 / Ad 应变）。
"本地" 指 `arena/records/gui-data/submissions/` 里已有同名副本。

| 策略 | 哨兵 | 中重型/步兵 | 风格 | 本地 | 用途 |
| --- | ---: | --- | --- | :---: | --- |
| `claude_opus55_xhigh_2027_team` | 2771 | 2711/2731/2732/2761 | A60 D45 O90 T55 Ad45 | ✔ | 最弱基线，冒烟 |
| `claude_opus55_xhigh_2027_hold` | 2771 | 同上 | A25 D90 O55 T50 Ad35 | | 纯防守陪练 |
| `step5_2027_echo` | 2771 | 同上 | A68 D72 O95 T78 Ad95 | ✔ | 常规对手（默认） |
| `gemini38_2027_tech_overload` | 2771 | 同上 | A60 D85 O85 T90 Ad80 | ✔ | 常规偏防守 |
| `gemini38_2027_hunter` | 2771 | 同上 | A90 D60 O80 T85 Ad95 | ✔ | 高进攻压力 |
| `gemini38_2027_blitz` | 2771 | 同上 | A85 D65 O95 T90 Ad85 | | 快速锁点 |
| `gpt61_2027_control` | 2771 | 同上 | A60 D65 O95 T90 Ad80 | ✔ | 常规 / 锁点 |
| `gpt61_2027_pressure` | 2771 | 同上 | A80 D65 O95 T90 Ad80 | | 协同压制 |
| `gpt61_2027_trident` | 2772 | 2712/305/305/2763 | A95 D55 O95 T90 Ad85 | | 高压（非 Sol-Max） |
| `gpt61_sol_max_2027` | 2772 | 2712/305/305/2763 | A80 D90 O98 T95 Ad90 | 内置 | 当前压力测试 |
| `deepseek_flash_2027_anchor` | 2771 | 2711/2731/2732/2761 | A78 D92 O100 T92 Ad82 | | 守家夺锚 |
| `dsv41_1017_heavy` | 2771 | 同上 | A45 D95 O100 T75 Ad60 | | 重装断粮 |
| `dsv41_1017_pair` | 2771 | 同上 | A70 D75 O100 T90 Ad75 | | 中等强度双锚 |
| `dsv41_1017_sentry` | 2771 | 同上 | A55 D85 O100 T80 Ad70 | | 釜底抽薪 |
| `dsv41_2027_control` | 2771 | 同上 | A60 D75 O100 T80 Ad65 | | 锁点 |
| `dsv41_1017_pair_omni` | 2771 | 2713/303/301/2762 | A70 D75 O100 T90 Ad75 | | 全向底盘阵容 |
| `dsv41_1017_pair_s2772` | 2772 | 2711/2731/2732/2761 | A70 D75 O100 T90 Ad75 | | 自复位哨兵 |
| `dsv41_1017_sentry_dual_arm` | 2772 | 2712/304/302/2763 | A55 D85 O100 T80 Ad70 | | 双臂重装阵容 |
| `gpt61_2027_lineup_assault` | 2771 | 2711/4/7/2761 | A60 D65 O95 T90 Ad80 | | 轻步兵突击阵容 |
| `gpt61_2027_lineup_dual_arm` | 2772 | 2712/304/302/2763 | A60 D65 O95 T90 Ad80 | | 双臂阵容 |
| `gpt61_2027_lineup_omni` | 2771 | 2713/303/301/2762 | A60 D65 O95 T90 Ad80 | | 全向阵容 |
| `gpt61_2027_lineup_serial` | 2772 | 2712/305/3/2763 | A60 D65 O95 T90 Ad80 | | 串联腿阵容 |

## 建议的调优对手集

单对手调参容易过拟合，建议固定 3 档、每档至少 2 个 seed：

| 档位 | 对手 | 目的 |
| --- | --- | --- |
| 常规 | `step5_2027_echo`、`gemini38_2027_tech_overload` | 代表比赛平均强度，避免策略退化成只针对 Sol-Max |
| 中等 | `dsv41_1017_pair`、`gemini38_2027_blitz` | 检验对锁点 / 双锚的适应 |
| 高压 | `gpt61_sol_max_2027`、`gpt61_2027_trident` | 上限与稳定性，防止参数过拟合常规对手 |

`gpt61_sol_max_2027` 已在 app 的 `examples/` 里，是 `run.py --opponent` 的默认值；
其余从策略库目录直接给路径即可。

## 用法

`run.py` / `tools/tune_utility.py` 的 `--opponent` 既接受策略库 key，也接受目录：

```bash
# 直接用策略库目录（无需 GUI 的 strategy-library 缓存）
python3 arena/python/sentry_arena/run.py --duration 180 --seed 1 \
  --opponent arena/runtime/arena-strategies/strategies/step5_2027_echo

# 调参时传对手目录
python3 tools/tune_utility.py --mode pilot --duration 180 --seeds 1 2 3 \
  --opponent arena/runtime/arena-strategies/strategies/dsv41_1017_pair
```

### 阵容：保留对手原生底盘

Arena 有两种阵容模式：共享 `team_lineup`（双方必须完全一致）和 free battle
`lineups={"red": [...], "blue": [...]}`。`run.py` 现在用后者：红方是本地
2773，蓝方直接取对手 `manifest.json` 的 `team_lineup`。

**不要**把对手的 2771 / 2772 改成 2773。对手策略按型号分支，改写会直接关掉它们的
串联腿 / 全向能力。同一 seed、同一对手策略，只换蓝 7 底盘（90 s）：

| 蓝 7 | 结果 | 控制 | 伤害 | 击杀 | 我方阵亡 |
| --- | --- | --- | --- | --- | ---: |
| 2771 原生 | blue 胜 | 0 : 0 | 460 | 0 | 1 |
| 2773 改型 | red 胜 | 126.9 : 0 | 2415 | 7 | 0 |

因此 `arena/records/opponents/*_l2773` 只用于「双方同底盘」的受控对照，
不能当调优主口径；早期 `_l2773` 的评估结果都偏乐观。

受控对照需要变体时再用：

```bash
python3 tools/opponent_variant.py dsv41_1017_pair \
  arena/records/opponents/dsv41_1017_pair_l2773 --set 7=2773
```

## 注意

- GUI（8777）的「策略库」同步当前失败：运行时带 `socks://127.0.0.1:7890` 代理，`httpx` 不接受该 scheme。
  本地已有整份解包目录，按上面的路径用法即可；如需在 GUI 里选，手工复制到
  `.arena_data/strategy-library/versions/<sha>/strategies/` 并写 `active.json`。
- 2026 规则的 73 个策略不要用于 2027 评估（`rules_profile` 不同，`load_submission` 会拒绝）。
- `mode=adaptive` 是单机练习策略（对应某个机器人型号），不是整队对手，只能做单兵 1v1。