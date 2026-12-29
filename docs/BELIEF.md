# 信念层（Belief）数据契约

> 本文档是信念层字段的单一事实来源：记录 `WorldState` 各子状态的字段含义、单位、来源消息字段、
> 解码位置与有效性判定。类型定义见 `sentry_decision_core/include/sentry_decision_core/world_state.hpp`，
> 位段解码见 `referee_protocol.hpp`，消息契约见 `sentry_interfaces/msg/` 与 `docs/INTERFACES.md`。

## 1. 定位与数据流

- 决策（战略 / 任务 / 技能 / BT 节点）**只读信念层** `WorldState`，不直接接触 ROS。
- 信念层 `WorldModel::snapshot(now)` 从三个输入端口取数据并判新鲜度：`UpstreamSource` /
  `OdometrySource` / `NavigationSink`（`sentry_decision_core/include/sentry_decision_core/io.hpp`）。
- 输入端口有实机 / 仿真 / 回放三种实现，`WorldModel` 本身不感知差异。

```mermaid
flowchart LR
  subgraph Up[上游]
    MCU[MCU / 自瞄视觉数据] -->|sentry_interfaces| RIONode[RosIoNode]
    Sim[referee_sim_node / RefereeSimulator] -->|同 4 条消息| RIONode
  end
  RIONode -->|sentry_bridge 解码合并| RS[UpstreamState]
  Replay[ReplaySource] -->|按时刻回放| RS
  Odom[odom / Nav2] --> WM
  RS --> WM[WorldModel 信念融合 + 有效期]
  WM --> WS[WorldState]
  WS --> Tactical[战略 / 任务 / 技能 / BT]
```

- **实机**：`RosIoNode`（`sentry_decision_io`）订阅 4 条上行 + odom，
  `sentry_bridge` 把消息字段合并进 `UpstreamState`。
- **本地仿真**：`referee_sim_node` 发同样的 4 条消息 + odom，`RosIoNode` 照常消费；
  离线仿真库仍保留 `RefereeSimulator` + `NavSimulator`，由 `sentry_decision_sim` 使用。
- **回放**：`ReplaySource`（`sentry_decision_core/include/sentry_decision_core/replay.hpp`）按时刻回放同一批上游数据。
- **串口字节层**：auto-aim 侧已实现 v1 帧收发，MCU 固件待实现；决策侧不接触串口，
  `sentry_interfaces` 是决策与 auto-aim 之间的契约，auto-aim ↔ MCU 的字节帧见
  `auto-aim-new/docs/serial_protocol.md` §2。

## 2. 类型定义位置

| 内容 | 文件 |
| --- | --- |
| `WorldState` / `UpstreamState` / `SelfState` / `NavState` / `EnemyState` / `AllyRobot` / `OutpostTrend` / `EngagementState` / `AdvantageState` | `src/sentry_decision_core/include/sentry_decision_core/world_state.hpp` |
| `HpSafety` | `src/sentry_decision_core/include/sentry_decision_core/world_state.hpp` |
| `GameStatus` / `EventCode` / `SentryInfo1/2/3` / `SentryStance` 与位段解码 | `src/sentry_decision_core/include/sentry_decision_core/referee_protocol.hpp` |
| 消息定义（上行 / 下行） | `src/sentry_interfaces/msg/*.msg` |
| 消息 -> `UpstreamState` 合并 | `src/sentry_decision_io/src/sentry_bridge.cpp` |
| 超时阈值 | `sentry_decision_core/include/sentry_decision_core/world_model.hpp`（`WorldTimeouts`） |
| 实机 IO 订阅 / 发布 | `src/sentry_decision_io/src/ros_io_node.cpp` |

## 3. 有效性判定

- `WorldModel` 分别对 upstream / odom / nav 按超时判定：默认 upstream 500ms、odom 500ms、nav 500ms
  （odom 可放宽以适配由点云回调驱动、约 10Hz 的 `/odometry`）。
- `RosIoNode` 额外要求 **`GameInfo` 与 `SentryInfoOnline` 都出现过**才返回就绪
  （`upstream_sources_ready`）：只到其中一条时缺失字段会以默认 0 参与决策，可能被误判为「0 血 / 阵亡」。
- `upstream.valid=false` 时 `SafetySupervisor` 触发急停（撤销导航目标 + 速度清零）。
- 状态变化只打印一次（`upstream data stale / recovered` 等）。

## 4. UpstreamState 字段字典

| 字段 | 类型 / 单位 | 来源（消息字段） | 说明 |
| --- | --- | --- | --- |
| `stamp` / `valid` | TimePoint / bool | IO 侧 | 由 `WorldModel` 按 stamp + 超时消费 |
| `game_status` | `GameStatus` | `GameInfo.game_status` | `decode_game_status`：0-5，其余 kUnknown |
| `game_time_remaining` | int / s | `GameInfo.game_time_remaining` | 剩余时间 |
| `coins` | int | `GameInfo.coin_remaining` | 己方剩余金币 |
| `manual_point` | Point2D / m | `GameInfo.manual_point_x/y` | 手动目标点（minimap 系） |
| `manual_key` | int | `GameInfo.manual_key` | 手动按键 |
| `detect_color` | int | `GameInfo.detect_color` | 红蓝方，**编码待确认，当前只存不判** |
| `base_hp` | int | `TeamInfo.base_hp` | 己方基地血量 |
| `our_outpost_hp` | int | `TeamInfo.outpost_hp` | 己方前哨站血量 |
| `enemy_outpost_hp` | int | `GameInfo.enemy_outpost_hp` | 敌方前哨站血量 |
| `enemy_base_hp` | int | `GameInfo.enemy_base_hp` | 敌方基地血量 |
| `can_rebuild_outpost` | bool | `GameInfo.can_rebuild_outpost` | 己方是否可重建前哨站 |
| `our_outpost_control` | `OutpostControl` | `event_data` bit 28-29 映射 | 己方半场前哨阵地：完全 / 临时 / 未控制；2027 解码已接入 |
| `enemy_outpost_control` | `OutpostControl` | `event_data` bit 30-31 映射 | 对方半场前哨阵地：完全 / 临时 / 未控制；2027 解码已接入 |
| `our_outpost_owner` | `OutpostOwner` | `WorldModel` belief | 己方半场前哨站归属：我方 / 敌方 / 未知 |
| `enemy_outpost_owner` | `OutpostOwner` | `WorldModel` belief | 对方半场前哨站归属：我方 / 敌方 / 未知 |
| `self_hp` | int | `SentryInfoOnline.self_health` | 自身血量 |
| `self_ammo` | int | `SentryInfoOnline.bullets_remaining` | 自身允许发弹量 |
| `cooling_value` | int | `SentryInfoOnline.cooling_value` | 冷却值 |
| `heat_limit` | int | `SentryInfoOnline.heat_limit` | 热量上限 |
| `current_heat` | int | `SentryInfoOnline.current_heat` | 当前热量 |
| `energy_ratio` | int / % | `SentryInfoOnline.energy_ratio` | 底盘能量比例 |
| `gimbal_yaw_deg` | double / deg | `SentryInfoOnline.speed_monitor_angle` | 测速模块朝向（正北 0） |
| `capacitor_capacity` | int / % | `SentryInfoOffline.capacitor_capacity` | 电容容量 |
| `event` | `EventCode` | `GameInfo.event_code` / `event_code_2` | 2027 `0x0101` 位段，已按 `own_color` 映射成 own/enemy |
| `info1` | `SentryInfo1` | `SentryInfoOnline.sentry_info_1` | 兑换与复活（`can_free/instant_resurrect`、成本等） |
| `info2` | `SentryInfo2` | `SentryInfoOnline.sentry_info_2` | 脱战、剩余可兑换、姿态（`stance`） |
| `info3` | `SentryInfo3` | `SentryInfoOnline.sentry_info_3` | 各姿态剩余时长 |

> **2027 场地事件**：`0x0101` 拆成 `event_data` / `event_data_2`；前哨阵地控制状态在
> `event_data` bit 28-31（R/B 各 2 bit），基地控制状态在 `event_data_2` bit 0-3。
> 前哨控制 2 bit 的取值：0 己方完全控制 / 1 己方临时控制 / 2 己方未控制；3 为保留值，
> 解码为 `kNotOwned`。注意：0x0101 直接链路看不到「敌方完全控制 / 敌方临时控制」的区别，
> 需要这项信息时只能用 `GlobalUnitStatus`（1-4 四态，服务器→自定义终端），当前决策链路未接入。
> `RosIoNode` 已在 `merge(GameInfo)` 中把解码后的 `our_outpost_control` /
> `enemy_outpost_control` 写入 `UpstreamState`，Task 层不再看到恒定的 `kNotOwned`。
> R/B → own/enemy 的映射在本层用 `RosIoNode` 的 `own_color` 参数做一次，Task 层不出现红蓝。
> `GameInfo.event_code_2` 已加入消息，auto-aim 已转发；MCU 固件未按 33 B 上行前按 0 处理，此时基地控制状态不可用，前哨控制不受影响。
>
> **前哨站增益点**：只有己方完全控制且前哨站 `hp > 0` 时才可回血/兑换；前哨站被击毁后 buff 失效，但中央高地增益点仍可作为占点输入。
>
> **前哨站归属 belief**：前哨站不会回血，HP 上升只可能来自重建。按规则 5.6.1，
> 重建只发生在「一方完全控制 -> 另一方完全控制」，因此 HP 上升时归属反转；
> 1 s 后若能看到 full 控制方，用它校正。`kOwnTemporary` 不用于校正，因为
> 「我方临时控制」也可能对应敌方归属。归属我方 / 未知时 `Outpost` 不允许攻击。

> 复活（规则 5.2.2）：`info1.can_free_resurrect`（bit 19）表示当前可否确认免费复活，
> 仿真裁判在待复活（`self_hp<=0`）期间置 1；`can_instant_resurrect`（bit 20）与成本（bit 21-30）
> 来自裁判。决策只消费标志，不感知读条；读条与结算建模在 `sentry_decision_sim`（见 ARCHITECTURE §14.4）。

> 注：`SentryInfoOnline.sentry_pos` 当前**未合并**；自身位姿来自 odom（见 `SelfState.pose`）。
> `SentryInfoOffline` 的目标锁定字段（`is_get` / `armor_pos` / `armor_num`）当前**未接入**（见 §7）。

### 4.1 WorldState 派生字段

| 字段 | 类型 | 来源 | 说明 |
| --- | --- | --- | --- |
| `supply_claimed_minutes` | int | `TaskRunner` 信念跟踪 | 己方补给区免费发弹已领取到第几个整分钟；只在补给区内观测到 `self_ammo` 正增量、且 `info1.ammo_exchanged_local` 未同步增加时更新 |
| `our_outpost_trend` / `enemy_outpost_trend` | `OutpostTrend` | `WorldModel` | 前哨站最近 1 s 血量差 + 最近 1.5 s 是否掉血；只供策略判断，不进入上行/下行协议 |
| `engagement` | `EngagementState` | `WorldModel` | 交战态：自身掉血，或非 `Outpost` 任务下开火扣弹时记一次交战，`engaged` 持续 5 s；`last_target` / `last_shot` / `last_damage` 为最近一次事件时间。`firing_is_engagement` 由调用方（bridge）按当前是否在做 `Outpost` 任务传入 |
| `advantage` | `AdvantageState` | `WorldModel` | 运行时优势度：`macro`（基地/前哨血量差与控制差）+ `micro`（自身掉血累计，含阵亡惩罚，随时间回升）+ `time_bonus`（开局优势，随时间衰减）；限幅后做一阶低通，`value` 为策略消费值，`macro` / `micro` / `time_bonus` 保留原始分量用于观测；`valid=false` 时策略退回只用宏观项 |
| `hp_safety` | `HpSafety` | `WorldModel` | 自身血量安全度（`0..1`，越小越危险）：`macro = clamp01(hp/max_hp - ammo_weight * clamp01((ammo_ref - ammo) / ammo_ref) + advantage_weight * clamp(advantage.macro + advantage.time_bonus, -1, 1))`；优势度只取宏观项与时间补偿项（优势度自身的受击 `micro` 不并入，避免与这里的受击记忆重复）；`micro` 为非线性受击密度记忆（每次掉血按当前短时受击密度加权累加，不随时间恢复，仅在血量回满时清零）；`value` 为 `clamp01(macro - micro_weight * micro)` 经一阶低通后的结果；`valid=false` 时策略退回用血量比例 |

> 后续新增的派生状态在实现后补入本表；字段的语义与策略用法见
> [strategy_2027/POLICY.md](strategy_2027/POLICY.md)。

## 5. SelfState 字段

| 字段 | 来源 | 说明 |
| --- | --- | --- |
| `pose` | `nav_msgs/Odometry`（`RosIoNode.odom_sub_`） | 位置 + 由四元数解出的 yaw；`odom_frame` 非空时经 TF `map->odom` 转为 map 系 |
| `vx` / `vy` / `wz` | odom twist | 速度 |
| `imu` | - | 保留，决策暂未使用 |
| `valid` | - | 由 `WorldModel` 按 odom 超时判定 |

## 6. NavState 字段

| 字段 | 来源 | 说明 |
| --- | --- | --- |
| `pose` / `current_goal` | `NavigationSink::status()` | 实机由 Nav2 action client 回写，仿真由 `NavSimulator` 回写 |
| `reached` / `failed` | 同上 | action result 的 SUCCEEDED / ABORTED |
| `valid` | - | 由 `WorldModel` 按 nav 超时判定 |

## 7. EnemyState / AllyRobot（当前留空，待接入）

当前**没有**任何 IO 代码填充以下字段，属于已知缺口（P3 暂留空）：

| 字段 | 期望来源 | 现状 |
| --- | --- | --- |
| `EnemyState.valid` / `position` / `target_valid` / `target_armor_id` | `SentryInfoOffline.is_get` / `armor_pos` / `armor_num` | 未合并，恒为 false / 空 |
| `WorldState.allies` | `TeamInfo.allies[4]` | 未合并，恒为空 |

影响：`enemy_valid` 恒为 false，网页面板「有效」行不会出现 enemy；依赖敌方位置 / 队友位置的策略不可用。
`IfEnemyOutpostDead` 用的是已接入的 `enemy_outpost_hp`，不受影响。接入时需确认话题名、频率与坐标系，
并更新本文档。雷达 / 变形相关字段当前已从协议与信念层移除，待启用时再加。

## 8. 变更流程

1. 协议位段变更：先改 `referee_protocol.hpp` 与对应单测；
2. 消息字段变更：改 `sentry_interfaces/msg/` 与 `sentry_bridge.cpp`；
3. 更新本文件对应表格与 `docs/INTERFACES.md`；
4. 若影响超时 / 有效性，同步 `WorldModel` 与 `RosIoNode`。
