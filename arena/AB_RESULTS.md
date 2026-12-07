# Arena 哨兵 A/B 结果（2026-11-26）

## 设定

- Arena-1: `0.8.0-beta.2`
- engine_hash: `43e14f5ca5c687c95230af7644be750de7e60f2c3509779ce5addb2cef6eb515`
- rules_hash: `d0338c14c310721f7ce1c19864e889a541532f398fabf6975615a1ed7a6c31d6`
- 地图: `RMUC27_arena`
- 阵容: `1:2712 / 3:305 / 4:305 / 6:2763 / 7:2772`
- 对手: `gpt61_sol_max_2027`
- 队友: 红方 1/3/4/6 使用 `gpt61_sol_max_2027` baseline，7 号由决策桥覆盖
- 两轮：Round 1 简单执行器；Round 2 baseline 低层 + 决策层覆盖导航

## Round 1：简单执行器，420 s

- 执行器: `sdk.navigate` + 简单脱困；简单几何瞄准
- seed 1..20，rule / utility 各 20 局

| policy | W/L/D | deaths/game | damage | kills | red control | blue control |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rule | 0/20/0 | 2.70 ± 1.53 | 1215 ± 477 | 3.0 | 26.5 | 301.2 |
| utility | 0/20/0 | 5.60 ± 0.88 | 354 ± 257 | 1.1 | 9.9 | 323.7 |

任务时间占比：

| policy | Navigate | Scan | Outpost | Heal | Resource | Respawn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rule | 7.4% | 60.3% | 0.0% | 15.1% | 0.0% | 16.2% |
| utility | 24.1% | 0.0% | 0.0% | 37.3% | 0.0% | 35.0% |

诊断：utility 的 Heal 导航失败 1867 次 / rule 565 次；Navigate 失败 993 / 129。
复活后常卡在 `(7.4, 12.8)` 附近，去 `own_base_supply` 的路径被地形挡住。
这轮差距主要由执行器放大，不能作为 utility 的最终结论。

## Round 2：baseline 低层 + 决策层，120 s

- 低层：baseline `drive/unstick` 负责脱困、底盘运动；baseline sentry 的
  `aim/fire/posture` 作为固定战斗控制器；
- 高层：rule/utility 只决定 Task；`Navigate` / `Heal` 时覆盖 `move/heading`；
- `Scan` / `Outpost` 时保留 baseline 的战斗动作；
- 两臂使用同一低层控制器，减少瞄准/脱困差异对 A/B 的影响。

| policy | W/L/D | deaths/game | damage | kills | red control | blue control |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rule | 0/20/0 | 1.60 | 759 | 1.6 | 0.452 | 80.600 |
| utility | 1/19/0 | 1.40 | 562 | 1.4 | 1.540 | 77.277 |

任务时间占比：

| policy | Navigate | Scan | Outpost | Heal | Resource | Respawn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rule | 6.0% | 57.6% | 0.0% | 9.6% | 0.0% | 20.9% |
| utility | 50.5% | 0.0% | 0.0% | 14.9% | 0.0% | 19.6% |

配对观察：

- utility 死亡数 `1.40`，低于 rule `1.60`；
- utility 拿到 1 胜（seed 7），rule 0 胜；
- utility 伤害 `562`，低于 rule `759`；
- utility 仍有 50.5% 时间在 Navigate，完全没有 Scan/Outpost。

导航稳定性：

| policy | nav_failed 样本 | Heal 失败 | Navigate 失败 |
| --- | ---: | ---: | ---: |
| rule | 2017 / 24020 | 1152 | 203 |
| utility | 8460 / 24020 | 2081 | 1466 |

## 结论

1. 加入 baseline 低层控制器后，utility 的死亡数从 `5.60` 降到 `1.40`，说明 Round 1 的
   巨大差距主要来自 Heal/Navigate 执行失败，而不是 utility 决策本身。
2. 在固定低层控制器下，utility 的生存略好于 rule，但伤害更低，且把一半时间花在
   Navigate 上；utility 的 Task 选择仍偏向“移动到某个点”，而不是 Scan/Outpost。
3. 导航仍不够稳定：20 局合计 utility 有 8460 个 `nav.failed` 样本（rule 2017）；
   Heal/Navigate 路径问题尚未解决。因此还不能宣称“导航稳定”或给出最终策略结论。

## 复现

Round 1（简单执行器，420 s）：

```bash
PY=arena/runtime/arena-1-0.8.0-beta.2/opt/Arena-1/resources/runtime/python/bin/python3
$PY arena/python/sentry_arena/batch.py --duration 420 \
  --seeds 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 \
  --workers 4 --opponent gpt61_sol_max_2027 --teammates baseline \
  --out-dir arena/records/ab-420-full
```

Round 2（baseline 低层，120 s）：

```bash
$PY arena/python/sentry_arena/batch.py --duration 120 \
  --seeds 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 \
  --workers 4 --opponent gpt61_sol_max_2027 --teammates baseline \
  --out-dir arena/records/ab-hybrid-120-full
```

原始报告不提交：

- `arena/records/ab-420-full/ab-report.md`
- `arena/records/ab-hybrid-120-full/ab-report.md`

## Round 6 诊断（未提交实验）

尝试了三种更底层的修正，均未改善，已回退：

1. 在 Arena `navigation.nodes` 上做 A*，并把中央高地窄条
   `x=9.18..9.99, y=5.47..9.93` 标为禁行区；
2. 覆盖导航 move 时移除 baseline 的 `brake`；
3. 把 baseline 动作里的 `power` 强制钳到哨兵 `power_limit`。

结果 `reached` 仍为 0；典型目标最近距离仍在 1.5–7.5 m。哨兵会在
`(9.0, 6.8)` 附近反复进出平台窄条，但无法通过。

这说明不是路径搜索、刹车或功率单一因素，而是 2772 哨兵 + 当前
baseline 低层控制器在该地形上的通过能力不足。继续在适配层调参无法解锁
“稳定到达”。

## Round 5 诊断（未提交实验）

在检测到位置停滞时，尝试 `jump` + 垂直方向 strafe，让轮足从 bevel 脱离。

- 120 s utility seed 1：死亡 2 → 1，Respawn 329 → 190，说明能离开部分卡点；
- 但 `reached` 仍为 0，目标仍然只能接近到约 1 m；
- 实验未提交，已回退。

结论不变：需要避开通往中央高地的路径（地面层 waypoint），或换一套能稳定跨越 bevel 的
低层控制器；仅靠卡住后随机跳/横移不能保证到达。

## Round 4 诊断（未提交实验）

尝试了两种路径层改动，均未改善，已回退：

1. 先吸附到最近 `navigation.nodes` 节点，再走最后一段；
2. 按 graph 逐 waypoint 跟随。

`reached` 仍为 0。对 seed 1 的 120 s utility 日志，最典型的卡点在
`(9.22, 7.20)`，位于中央高地平台的 bevel/边缘：

- 每一拍 `move` 约 0.9，但位置完全不变；
- `unstick` 左右交替，`nav.failed` 来回切换；
- 云台/开火正常，底盘无法脱离平台边缘。

这说明问题已经不在“找哪个点/怎么走”，而是当前低层控制器（baseline drive + sentry
模型）无法从中央高地 bevel 脱困。继续改 waypoint 或到达半径没有意义。

## Round 3 诊断（未提交实验）

为验证是否只是到达阈值问题，做了两组实验：

1. 把 `arrive_radius` 从 0.15 放宽到 0.19（仍小于 core 的 0.2）：`reached` 仍为 0。
2. 在离目标 2 m 内、`drive` 返回零方向时直接朝目标推进：`reached` 仍为 0。

两组实验都未改善，已回退。对 seed 1 的 120 s utility 日志统计，目标最近接近距离：

| 目标 | 最近距离 |
| --- | ---: |
| `own_outpost_side` (10.83, 9.30) | 1.02 m |
| `own_base_supply` (1.70, 12.59) | 3.14 m |
| `enemy_outpost_opposite` (12.17, 3.70) | 4.69 m |

说明不是阈值问题，而是目标点与当前瞬时方向导航不匹配：多数目标不在导航图上，
`drive` 在离目标约 1 m 处就无路可走。下一步必须做 waypoint 图搜索/路径跟随，
而不是继续调到达半径或短距离启发式。

## 下一步

1. 真正修导航：在 `sdk.navigate` 的图搜索之上做 waypoint 跟随，或直接复用 baseline 的
   `drive` + 多段路径；目标是把 utility 的 `nav.failed` 降到 rule 量级。
2. 处理 weak：复活后先到己方基地/前哨清 weak，再回补给区。
3. 用 420 s、20 seed 重跑 Round 2，再判断 utility 是否值得继续调参。
4. 之后再加 Outpost/Scan 的站位与瞄准策略。
