# 2027 策略现状（Policy）

> 当前模型：**UC-1 · 哨兵决策 2027**（Arena 本地策略库 key `uc1_2027`）。
> 定位：记录 RMUC 2027 哨兵策略**当前**的任务栏组织、额外机制与主策略打分结构。
> 字段契约见 [../BELIEF.md](../BELIEF.md)，Task 定义见 [TASK_CATALOG.md](TASK_CATALOG.md)，
> 分层 / 协议 / 仲裁见 [STRATEGY_LAYER.md](STRATEGY_LAYER.md)，点位见 [POINTS_2027.md](POINTS_2027.md)。
> 具体数值参数不在本文，统一在 `config/policies/rmuc27_utility.yaml`（rule A/B 在 `rmuc27.yaml`）。

## 1. 总览

```text
WorldModel.snapshot() → WorldState（含优势度、交战态、前哨趋势等派生状态）
        │
        ▼
TaskRunner
  ├─ 主任务栏：TaskPolicy（当前为 UtilityTaskPolicy）+ TaskRuntime
  ├─ 辅助栏：ResourceController（本地买弹）
  └─ 姿态栏：规划中（当前姿态由 Arena bridge 的 posture_for + executor 门控计算）
        │ TaskOutput / ActionRequest / nav_goal
        ▼
SafetySupervisor → NavGoalTracker / ActionDispatcher → bridge → Arena executor
```

策略由 `TaskRunner` 组合：`TaskPolicy` 是纯函数，只输出一个 `TaskPlan`；`TaskRuntime` 持有任务生命周期；
`ResourceController` 与主栏并列、独立 tick。当前默认配置（`rmuc27.yaml`）仍是 `RuleBasedTaskPolicy`，
`rmuc27_utility.yaml` 的 `strategy.use_utility=true` 切换到 `UtilityTaskPolicy`（Arena 评估使用后者）。

## 2. 任务栏

### 2.1 主任务栏

- 每时刻最多一个 active Task；`TaskPolicy` 在 `DecisionEpoch`（任务结束、事件）或无事件 1 s 门控时被调用。
- Task 是原子行为，不内嵌其他 Task；任务定义与完成条件见 [TASK_CATALOG.md](TASK_CATALOG.md)。
- 输出：`nav_goal`、`task_state`（1 Navigate / 2 Scan / 3 Outpost / 5 Heal / 6 Respawn，0 = idle）、`ActionRequest`。

| Task | 角色 | 一句话 |
| --- | --- | --- |
| `Navigate` | 主栏 | 导航到命名点（选点即主策略的选点问题） |
| `Scan` | 主栏 | 原地驻留 / 扫视，可开火；不自动结束，是默认兜底 |
| `Outpost` | 主栏 | 只下发 `TaskState=kOutpost`，由自瞄拆前哨；不含导航 |
| `Heal` | 主栏 | 回基地补给区或己方完全控制前哨增益点回血；基地确认免费发弹 |
| `Respawn` | 主栏 | 发送免费复活确认并等待 |
| `Resource` | 辅助栏 | 状态型本地买弹；不导航，不写主栏 `TaskState` |

`Tunnel`、`Rune` 暂不做，没有对应 `TaskState`。

### 2.2 Resource 辅助栏

- 实现：`ResourceController`（[resource_controller.hpp](../../src/sentry_decision_core/include/sentry_decision_core/resource_controller.hpp)）+ `ResourceTask`。
- 只做**本地** 17 mm 买弹（`DecisionActionKind::kAmmoExchange`，`kind=1`）；远程买弹 / 远程回血 / 立即复活在工厂里存在，但策略不生成。
- 兑换点：`own_base_supply`、`own_outpost_buff`、`enemy_outpost_buff`（后两者要求己方完全控制且前哨存活）。
- 触发：在兑换点驻留达到 `resource.dwell_s`、`self_ammo <= resource.low_ammo`、且不处于重试冷却；
  基地还有未领取的免费批次时先让主栏 `Heal` 领免费弹，辅助栏不重复花金币。
  前哨增益点不设“免费批次多就不买”的额外硬门槛；是否去基地领免费弹由主策略的补给打分决定。
- 额度：`min(resource.batch, resource.match_cap - 已兑换, 1000 - 已兑换, coins - resource.reserve_coins)`，
  按最小兑换单位取整；`resource.match_cap`（默认 300）限制哨兵整场本地兑弹，免费领取不计入该额度。
  发送后 `ResourceTask` 只等 5 s 到账确认，不重发。
- 与主栏关系：不改主栏 `task_state` / `nav_goal`；bridge 仅当主栏本拍没有 action 时才下发辅助栏动作。

### 2.3 姿态栏（规划中，尚未实现）

- 当前实现不在任务栏里：Arena bridge 的 `posture_for(task_state, hp, ammo, max_hp, invulnerable)` 按
  当前任务、血量和弹药给出 `attack` / `defense` / `move` 与是否强化（`posture_enhanced`），
  executor 再做 5 s 切换冷却、枪口对准门控（未对准不强化进攻、`Scan` 回退防御）和复活保护期覆盖。
- 计划：收拢为 C++ 里的独立辅助栏（与 `ResourceController` 同构），阈值外置到配置，并消费血量安全度（§3.4）。
- 前置缺口：`invulnerable`、枪口对准状态、当前姿态 / 强化预算计时尚未进入 `WorldState`；
  真实 ROS 的 `DecisionCommand.msg` 也还没有姿态字段。

## 3. 额外机制

### 3.1 优势度 `AdvantageState`

- 维护者：`WorldModel::update_advantage`；每 tick 更新，结果在 `WorldState.advantage`。
- 组成：
  - `macro`：无状态宏观项，由双方基地血量差、前哨血量差、前哨控制差加权（含 `utility.advantage_prior` 先验）；
  - `micro`：有状态微观项，自身每掉一次血按 `掉血 / max_hp` 扣分，阵亡再扣一次，存活时按固定速率回升，限幅；
  - `time_bonus`：开局优势项，随比赛时间衰减到 0；
  - `raw = clamp(macro + micro + time_bonus)`，再按 `utility.advantage_filter_tau_s` 做一阶低通，得到 `value`。
- 策略用法：`UtilityTaskPolicy` 只消费滤波后的 `value`（`valid=false` 时退化为只用宏观项公式）；
  在 `score_navigate` 中按 `advantage * point_weight(point)` 叠加，即优势时倾向进攻半场、劣势时倾向己方半场点位。

### 3.2 交战态 `EngagementState`

- 维护者：`WorldModel::update_engagement`；结果在 `WorldState.engagement`。
- 判定：自身掉血一定算交战；开火扣弹只在 `firing_is_engagement=true` 时算（bridge 在当前执行 `Outpost` 时传 `false`，拆前哨不算与机器人交战）。
- `engaged` 为最近一次交战事件起 5 s 内为真。
- 策略用法：交战时不再生成 `Outpost` 候选；给 `Scan` 加成交战加成；敌方前哨“可打”条件要求非交战。

### 3.3 前哨站血量趋势 `OutpostTrend`

- 维护者：`WorldModel::update_outpost_trend`；`our_outpost_trend` / `enemy_outpost_trend`。
- 字段：`hp_delta_1s`（最近 1 s 血量差）与 `under_attack`（最近 1.5 s 内是否掉过血）。
- 策略用法：`our_outpost_trend.under_attack` 计入 `own_risk`，提高回防 / 己方高地权重；
  敌方趋势目前只记录、未参与打分；`hp_delta_1s` 目前只保留用于观测。

### 3.4 血量安全度 `HpSafety`

- 维护者：`WorldModel::update_hp_safety`；结果在 `WorldState.hp_safety`（字段字典见 BELIEF §4.1）。
- 方向与优势度相反：**越小越危险**。`value` 经一阶低通，`macro` / `micro` 保留原始分量用于观测。
- 组成：
  - `macro`：`hp / max_hp`，减去弹量低于 `hp_safety.ammo_ref` 时的线性惩罚（`hp_safety.ammo_weight`），
    再加上优势度的宏观项与时间补偿项（`hp_safety.advantage_weight`；不并入优势度自身的受击 `micro`，避免与下面
    的受击记忆重复惩罚同一批伤害）。优势时安全度更高、更愿意留在敌方阵地，劣势时更保守；
  - `micro`：非线性受击记忆——每次掉血按当前短时受击密度加权累加（`recent` 按 `burst_tau_s` 无条件指数衰减，
    同一拍掉血越多放大越明显，放大系数 `burst_gain`）；`micro` 不随时间衰减，只在血量回满时清零，
    阵亡 / 重生 / 部分回血都不清；
  - `raw = clamp01(macro - micro_weight * micro)`，再按 `filter_tau_s` 一阶低通得到 `value`。
- 策略用法：`need_heal` = 血量未满且（血量 ≤ `nav.retreat_hp` 或安全度低于 `utility.safety_consider`），
  满足时生成回血候选并开始扣占点分；安全度低于 `utility.safety_critical` 时只保留 `Heal`。
  低弹/免费批次在敌方半场不再单独触发回基地；己方半场低弹仍会生成回基地补给候选（见 §4.3）。
  `need_heal` 成立后，补给偏好才参与基地 / 前哨增益点的目的地打分。安全度缺口进入基地回血 / 回城分
  （`utility.safety_weight`），低安全度对敌方半场导航、`Outpost` 与 `Scan` 扣分
  （`utility.safety_risk_weight`、`utility.strike_low_hp_penalty`）。`valid=false` 时策略退回用血量比例。
- 参数：`config/policies/<POLICY>.yaml` 的 `hp_safety.*`、`utility.safety_*` 与 `utility.strike_low_hp_penalty`。

## 4. Policy（UtilityTaskPolicy）

### 4.1 入口与流程

`UtilityTaskPolicy::decide(world, active_task, history)` 是纯函数：

1. 上游 / 自身无效或比赛非 running → 返回空计划；
2. 自身血量 ≤0 → 直接选 `Respawn`；
3. 由 `WorldState` 构造 Context（前哨控制 / 归属 / 风险 / 攻击 / 优势度 / 交战 / 血量弹药）；
4. 生成候选 `Heal` / `Navigate` / `Outpost` / `Scan`（见 4.2）；
5. 特殊过滤：低血（`critical_hp_ratio` 或 `safety_critical`）或正在 `Heal` 时，若候选里有 `Heal` 则只保留 `Heal`；
   （注意：`Heal` 候选本身是否生成由 4.2 的条件决定，低血过滤不会凭空造出 `Heal`）
6. 叠加续做 / 切换 / 上次任务修正（见 4.4）；
7. 取最高分，写 `rationale`（top 3 候选及分数）。

### 4.2 候选生成（硬条件）

| 候选 | 生成条件（均为过滤，不满足则不出现） |
| --- | --- |
| `Heal` @ 基地 | 基地点有效，且满足任一：`need_heal`（血量未满且（血量 ≤ `nav.retreat_hp` 或 `hp_safety.value` < `utility.safety_consider`））、已在基地且（有未领取免费批次 / 弹药低于 `nav.ammo_soft_low` 且金币与兑弹额度允许 / 未满血）。敌方半场安全时低弹和免费批次不再从场上触发回基地；己方半场低弹回基地由 `Navigate` 负责；已在基地的驻留额外加固定优先级加成 |
| `Heal` @ 前哨增益点 | 仅 `need_heal`；不因低弹被排除。区域优先级：位于中央 / 敌方区域且敌方前哨归我方完全控制且存活 → `enemy_outpost_buff`，否则位于中央 / 己方区域且己方前哨完全控制且存活 → `own_outpost_buff`；另加固定的区域优先加成（2.0，不再压过补给打分） |
| `Navigate` | 对 8 个命名点逐个生成（基地补给、双方前哨 buff、己方前哨高地侧 / 对面 / 正面、敌方前哨高地侧 / 正面）；其中 `own_base_supply` 仅在安全（`need_heal=false`）、低弹且位于己方半场时生成（已在基地附近则跳过，由基地 `Heal` 驻留负责）；距目标点 ≤0.2 m 不生成该点；超时 `30 s` |
| `Outpost` | 非交战、目标前哨归属敌方且血量 >0、自身在该侧任一打击点附近（`attack_radius`）；己方 / 敌方两侧各一候选 |
| `Scan` | 始终生成（兜底） |

`Resource` 不是主栏候选，由辅助栏单独处理。

### 4.3 打分（软权重）

所有候选生成后都是分数比较；硬条件只用于上表的合法性 / 触发条件。

- **`Navigate`**：各命名点有各自的基础分，由前哨控制 / 归属 / 风险 / 攻击 / 占点 / 高地驻留等派生（`score_navigate`）；
  基地补给点仅在己方半场安全低弹时参与，分数由弹药压力（`utility.own_half_return_ammo_weight`）、
  未领取免费批次与安全度缺口组成；已在同一高地时同区点衰减、敌方半场按 `own_risk` 扣分；
  最后减去路程代价并叠加 `advantage * point_weight(point)`。
- **`Heal`**：基地补给点按血量需求、极低血加分、未领取免费批次 × 弹药压力（`utility.base_free_batch_weight`）、
  路程代价打分；前哨增益点按血量需求、控制 / 风险 / 攻击、弹药压力 × 本地买弹吸引
  （`utility.buff_local_buy_weight`，随免费批次以 `utility.buff_local_buy_batch_discount` 衰减；金币不超过
  `resource.reserve_coins` 或整场兑弹额度用尽时该项为 0）等打分（`score_heal`）。
- **`Outpost`**：按攻击强度、前哨血量、己方风险、是否已在高地 / 正面、是否需占点、低血低弹扣分、
  敌方前哨早期时间窗惩罚（按距离衰减）、平静期加成、残血前哨加成、低血守位惩罚综合（`score_outpost`）。
- **`Scan`**：默认低分兜底；位于增益点或高地时按控制 / 风险 / 驻留给分，交战时加成，
  敌方前哨可打时让位给导航 / 进攻（`score_scan`）。
- **弹药与补给偏好（不是强制回城）**：`nav.ammo_soft_low` 决定何时产生弹药压力（低于它线性上升，
  0 发为 1），`nav.low_ammo` 不再给基地固定回城加成。
  - 安全（`need_heal=false`）：**敌方半场**不生成基地 `Heal` / `Navigate`，无论是否低弹、是否有免费批次都继续占点；
    **己方半场**低弹时生成基地补给 `Navigate`（按 `utility.own_half_return_ammo_weight`、未领取免费批次和安全度打分），
    不再继续占己方前哨；仅保留“已站在基地时完成本轮补给/回血”的驻留。
    半场以双方前哨增益点中点的 x 坐标分界，并用 `own_outpost_buff` 所在侧确定哪边是己方（地图 x 轴为长边）。
  - 危险（`need_heal=true`）：基地与前哨增益点按 `score_heal` 比较。基地按每批未领取免费弹加分
    （`utility.base_free_batch_weight`，批次最多计 4，按弹药压力缩放）；增益点按本地买弹加分
    （`utility.buff_local_buy_weight`，免费批次越多折扣越大，`utility.buff_local_buy_batch_discount`）。
    因此金币足够、免费批次少时留在增益点回血并买弹；免费批次多、金币不足或 `resource.match_cap` 用尽时
    更倾向回基地领免费弹。所有偏好均通过分数实现，`ResourceController` 不额外加免费批次硬跳过。
- **低血与安全度**：`nav.retreat_hp` 与 `utility.safety_consider` 共同决定 `Heal` 候选是否生成；
  `utility.critical_hp_ratio` 与 `utility.safety_critical` 作为“候选只剩 `Heal`”的过滤。
  安全度缺口进入基地 `Heal` / `Navigate` 分数，低安全度按比例扣减敌方半场导航、`Outpost` 与 `Scan` 的分数；
  原先散落在这些函数里的固定低血 / 低弹阈值已由 §3.4 的连续安全度与 `strike_low_ammo_penalty` 取代。

### 4.4 续做与迟滞

- 与 active task 完全相同的候选：加 `utility.continue_bonus`；与 active task 不同的候选：减 `utility.switch_penalty`；
- 与 `HistoryView.previous_task` 相同的候选：加 `utility.last_call_bonus`；
- 不设 `min_commit` / `lease`；是否可切换仍由任务级 `can_abort()` 决定，安全层可随时覆盖。
- 除 `Heal` 的临界血过滤外，没有“强制任务”；低血 / 低弹、交战、优势度都是通过候选生成条件或加权实现；
  安全时低弹在敌方半场不触发回基地，己方半场则通过回基地补给候选打分实现。

### 4.5 参数位置

| 内容 | 配置 |
| --- | --- |
| 本策略全部打分权重、迟滞、阈值、补给偏好权重 | `config/policies/rmuc27_utility.yaml`（`nav.*`、`utility.*`） |
| 辅助栏买弹阈值 / 批量 / 保留金币 / 整场兑弹上限 | 同上 `resource.*`（含 `resource.match_cap`） |
| 点位坐标 | 地图策略点位配置 / [POINTS_2027.md](POINTS_2027.md) |
| rule-based A/B 基线 | `config/profiles_rmuc27.yaml` + `rmuc27.yaml`（`strategy.use_utility=false`） |
