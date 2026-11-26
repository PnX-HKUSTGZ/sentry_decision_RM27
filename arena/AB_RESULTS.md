# Arena 哨兵 A/B 结果（2026-11-26）

## 设定

- Arena-1: `0.8.0-beta.2`
- engine_hash: `43e14f5ca5c687c95230af7644be750de7e60f2c3509779ce5addb2cef6eb515`
- rules_hash: `d0338c14c310721f7ce1c19864e889a541532f398fabf6975615a1ed7a6c31d6`
- 地图: `RMUC27_arena`
- 阵容: `1:2712 / 3:305 / 4:305 / 6:2763 / 7:2772`
- 对手: `gpt61_sol_max_2027`
- 队友: 红方 1/3/4/6 使用 `gpt61_sol_max_2027` baseline，7 号由决策桥覆盖
- 时长: 420 s，seed 1..20，rule 与 utility 各 20 局
- 执行器: `sdk.navigate` + 简单卡住恢复；简单几何瞄准；两臂共用

## 结果

| policy | games | W/L/D | deaths/game | damage | kills | red control | blue control |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| rule | 20 | 0/20/0 | 2.70 ± 1.53 | 1215 ± 477 | 3.0 | 26.5 | 301.2 |
| utility | 20 | 0/20/0 | 5.60 ± 0.88 | 354 ± 257 | 1.1 | 9.9 | 323.7 |

配对差异：

- 死亡数：utility 比 rule 平均多 `+2.9`（SD 1.77）；20 个 seed 中 utility 更差 18 个、持平 1 个、更好 1 个。
- 伤害：utility 比 rule 平均少 `-861`（SD 535）。

## 任务时间占比

| policy | Navigate | Scan | Outpost | Heal | Resource | Respawn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| rule | 7.4% | 60.3% | 0.0% | 15.1% | 0.0% | 16.2% |
| utility | 24.1% | 0.0% | 0.0% | 37.3% | 0.0% | 35.0% |

## 诊断

这不是一个干净的“utility 决策更差”的结论，执行层有明显混杂因素：

1. **Heal 导航失败率过高**：20 局中 rule 记录 565 次 `Heal: 导航失败`，utility 记录 1867 次；
   `Navigate: 导航失败` 分别为 129 / 993 次。
2. utility 大量进入 Heal/Respawn 循环，规则策略更多停留在 Scan。utility 的 72% 时间在
   Heal + Respawn，rule 为 31%。
3. 典型卡点：复活后在 `(7.4, 12.8)` 附近反复尝试去 `own_base_supply`，位置几乎不变，
   `sdk.navigate` 给的方向被墙体/地形挡住；现有 unstick 只有 0.7 s，无法脱困。
4. 复活后处于 weak 状态，去补给区的路径和回血条件更苛刻；当前执行器没有“先去基地/前哨
   清除 weak 再去补给”的策略。
5. 瞄准是简单几何控制器，rule/utility 两臂一致，因此不影响相对比较，但会压低绝对伤害。

因此，本轮结论应表述为：

> 在当前简单执行器下，utility 策略显著更差；但差异主要由 Heal/Navigate 执行失败放大，
> 还不能据此否定 utility 的决策质量。

## 复现

```bash
PY=arena/runtime/arena-1-0.8.0-beta.2/opt/Arena-1/resources/runtime/python/bin/python3
$PY arena/python/sentry_arena/batch.py --duration 420 \
  --seeds 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 \
  --workers 4 --opponent gpt61_sol_max_2027 --teammates baseline \
  --out-dir arena/records/ab-420-full
```

报告：`arena/records/ab-420-full/ab-report.md`（不提交）。

## 下一步

1. **先修执行器导航**：复用 baseline 的 unstick/路径跟随，或补一个 1.5 s 的多方向脱困；
   目标是 Heal/Navigate 失败率降到 rule 的量级。
2. **处理 weak**：复活后先到己方基地/前哨 zone 清 weak，再回补给区。
3. **再跑同一 A/B**；在执行器稳定前，不把胜负/控制度当 utility 的结论。
4. 之后再考虑 Outpost/Scan 的瞄准与站位优化。
