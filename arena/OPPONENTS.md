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

## 评估设定（2026-12-09 起）

- **队友 baseline**：1/3/4/6 使用规则书基线 `claude_opus55_xhigh_2027_team`——重型会去资源岛取件、做 1–4 级装配。此前用 `gpt61_sol_max_2027` 基线，重型全程锚定己方基地、不做经济，评估会被压着打。
- **排除钻规则空子的对手**：派一台机器人在敌方基地卡背面停车，靠“同时控制双方基地卡 +3/s”吃分。以下 7 个不再参与标定与调优：

```text
deepseek_flash_2027_anchor
dsv41_1017_sentry
dsv41_1017_sentry_dual_arm
dsv41_1017_pair
dsv41_1017_pair_omni
dsv41_1017_pair_s2772
dsv41_1017_heavy
```

排除后剩 **15 个** 2027 team 对手（`dsv41_2027_control` 打的是前哨卡，保留）。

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

实测结论见文末「实测标定」：不要按风格分档猜强度，按 420 s 的控制差与胜负选。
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
- `mode=adaptive` 是单机练习策略（对应某个机器人型号），不是整队对手，只能做单兵 1v1。## 实测标定（2026-12-08，旧口径，已作废）

> 旧口径用了 gpt61 队友基线并包含上面 7 个偷家策略；新口径的重跑见文末。

用 `tools/rate_opponents.py` 对全部 22 个 2027 team 对手跑 **420 s × 3 seed**（66 场），
原生阵容（红 2773、蓝保留 2771/2772），seed 固定 1/2/3。

> 早期 180 s 与第一轮 420 s 数据已作废：哨兵出库会卡在 `red_kerb_2` 拐角，
> 最长 353 s，测到的是卡死而不是策略（修复提交 `48f2b0c`）。

| 对手 | 蓝 7 | 胜/负 | 控制差 | 前哨差 |
| --- | ---: | ---: | ---: | ---: |
| `deepseek_flash_2027_anchor` | 2771 | 2/1 | +49.4 | +133 |
| `dsv41_1017_pair_omni` | 2771 | 3/0 | +121.7 | +393 |
| `gpt61_sol_max_2027` | 2772 | 2/1 | +180.1 | +500 |
| `gpt61_2027_lineup_dual_arm` | 2772 | 2/1 | +204.9 | -60 |
| `claude_opus55_xhigh_2027_team` | 2771 | 3/0 | +237.0 | -227 |
| `step5_2027_echo` | 2771 | 1/2 | +275.3 | +103 |
| `gpt61_2027_lineup_assault` | 2771 | 2/1 | +281.1 | -153 |
| `gpt61_2027_lineup_serial` | 2772 | 3/0 | +314.5 | +240 |
| `dsv41_1017_sentry_dual_arm` | 2772 | 3/0 | +328.8 | +293 |
| `claude_opus55_xhigh_2027_hold` | 2771 | 3/0 | +351.3 | -153 |
| `gpt61_2027_lineup_omni` | 2771 | 3/0 | +373.3 | -133 |
| `dsv41_1017_pair_s2772` | 2772 | 3/0 | +375.7 | +307 |
| `dsv41_1017_sentry` | 2771 | 3/0 | +393.5 | +20 |
| `gemini38_2027_hunter` | 2771 | 3/0 | +401.9 | -33 |
| `gpt61_2027_control` | 2771 | 3/0 | +403.0 | +313 |
| `gemini38_2027_tech_overload` | 2771 | 3/0 | +416.8 | -93 |
| `dsv41_1017_pair` | 2771 | 3/0 | +526.3 | +40 |
| `dsv41_1017_heavy` | 2771 | 3/0 | +639.6 | +13 |
| `dsv41_2027_control` | 2771 | 3/0 | +670.3 | -33 |
| `gpt61_2027_trident` | 2772 | 3/0 | +778.5 | +193 |
| `gemini38_2027_blitz` | 2771 | 3/0 | +803.8 | +227 |
| `gpt61_2027_pressure` | 2771 | 3/0 | +823.1 | +313 |

总体 66 场 60 胜 6 负。只有 `step5_2027_echo`（1/2）是负战绩，
其余最接近的是 `deepseek_flash_2027_anchor`（+49）、`gpt61_sol_max_2027`（+180）、
`gpt61_2027_lineup_dual_arm`（+205）。

### 建议的调优对手集

| 用途 | 对手 | 理由 |
| --- | --- | --- |
| 主力 | `deepseek_flash_2027_anchor` | 控制差 +49，最接近 |
| 主力 | `gpt61_sol_max_2027` | 2/1，控制差 +180，已知强队 |
| 主力 | `step5_2027_echo` | 1/2，唯一负战绩，必须保住 |
| 验收 | `dsv41_1017_pair_omni` | 3/0 但只 +122，靠边线取胜 |
| 验收 | `gpt61_2027_lineup_dual_arm` | 2/1，+205 |
| 验收 | `gpt61_2027_lineup_assault` | 2/1，+281，前哨差 -153 |

主力集同代必须固定（所有候选面对同一组），验收集只在收尾时用。

```bash
# 重建标定报告（不重跑）
python3 tools/rate_opponents.py --report-only --duration 420 --seeds 1 2 3 \
  --out-dir arena/records/rate420-all

# 只补某几个对手
python3 tools/rate_opponents.py --duration 420 --seeds 1 2 3 \
  --opponents step5_2027_echo,gpt61_sol_max_2027 --workers 6## 实测标定（2026-12-09，新口径）

15 个 2027 team 对手 × 3 seed × 420 s（45 场），队友为 claude 规则书基线，
红方 7 号由 C++ 战略层控制，蓝方保留原生阵容。

| 对手 | 蓝 7 | 胜/负 | 控制差 | 前哨差 | 伤害 | 阵亡 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `gpt61_2027_lineup_serial` | 2772 | 3/0 | +976.8 | +267 | 4355 | 0.00 |
| `gpt61_2027_lineup_dual_arm` | 2772 | 3/0 | +735.3 | +320 | 3947 | 0.00 |
| `dsv41_2027_control` | 2771 | 3/0 | +506.8 | +225 | 1935 | 0.00 |
| `gpt61_2027_trident` | 2772 | 3/0 | +492.1 | -20 | 5159 | 0.00 |
| `gemini38_2027_hunter` | 2771 | 3/0 | +470.5 | +25 | 4479 | 1.33 |
| `gpt61_2027_lineup_assault` | 2771 | 3/0 | +380.3 | +200 | 4990 | 0.00 |
| `gemini38_2027_blitz` | 2771 | 3/0 | +343.8 | +240 | 4533 | 0.33 |
| `step5_2027_echo` | 2771 | 2/1 | +342.7 | +28 | 3963 | 1.00 |
| `gpt61_2027_lineup_omni` | 2771 | 2/1 | +288.5 | +100 | 3935 | 0.33 |
| `gemini38_2027_tech_overload` | 2771 | 3/0 | +281.8 | +183 | 4176 | 0.67 |
| `claude_opus55_xhigh_2027_hold` | 2771 | 3/0 | +222.9 | +75 | 3848 | 0.33 |
| `gpt61_2027_pressure` | 2771 | 3/0 | +214.5 | -42 | 3812 | 0.33 |
| `gpt61_sol_max_2027` | 2772 | 2/1 | +192.9 | +500 | 3292 | 0.00 |
| `gpt61_2027_control` | 2771 | 2/1 | +149.6 | +210 | 3266 | 1.00 |
| `claude_opus55_xhigh_2027_team` | 2771 | 1/2 | -79.7 | +123 | 2563 | 1.33 |

总体 39 胜 6 负。唯一负战绩是对 `claude_opus55_xhigh_2027_team`（1/2）——
它和我们的队友是同一套基线，所以这一局几乎就是**纯哨兵对哨兵**的比较。

输的 6 局共性很明显：**阵亡**（claude seed2 死了 4 次、step5 seed3 死 3 次、
control seed2 死 2 次）加上**己方前哨被打到 15~120 血**（pressure seed2、step5 seed2）。

### 建议的调优对手集

| 用途 | 对手 | 理由 |
| --- | --- | --- |
| 主力 | `claude_opus55_xhigh_2027_team` | 1/2、−80，唯一负战绩；纯哨兵对比 |
| 主力 | `gpt61_2027_control` | 2/1、+150，seed2 只赢 14 |
| 主力 | `gpt61_sol_max_2027` | 2/1、+193，seed3 只输 32 |
| 验收 | `step5_2027_echo` | 2/1、+343，真实强队 |
| 验收 | `gpt61_2027_lineup_omni` | 2/1、+289，全向阵容 |
| 验收 | `gpt61_2027_pressure` | 3/0 但 seed2 前哨只剩 15 血 |

主力集同代固定（所有候选面对同一组），验收集只在收尾时用。

```bash
# 重建报告（不重跑）
python3 tools/rate_opponents.py --report-only --duration 420 --seeds 1 2 3 \
  --out-dir arena/records/rate420-claude

# 补测指定对手
python3 tools/rate_opponents.py --duration 420 --seeds 1 2 3 \
  --opponents claude_opus55_xhigh_2027_team,gpt61_2027_control --workers 6
```
