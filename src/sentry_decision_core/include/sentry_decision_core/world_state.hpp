#pragma once

#include <optional>
#include <vector>

#include "sentry_decision_core/referee_protocol.hpp"
#include "sentry_decision_core/types.hpp"

namespace sentry_decision {

// 决策可见的世界状态。字段按参考消息（sentry_interfaces 的 GameInfo /
// TeamInformation / SentryInfoOnline / SentryInfoOffline）对齐；
// 每个子状态的有效性由信念层按 stamp + timeout 判定。
//
// 注意：这里只是「决策视图」的聚合类型，不是通信协议本身；与下位机的字节帧
// 见 auto-aim-new/docs/serial_protocol.md。

struct UpstreamState {
  TimePoint stamp{};
  bool valid = false;

  // 比赛宏观状态（GameInfo）
  GameStatus game_status = GameStatus::kNotStarted;
  int game_time_remaining = 0;  // 剩余时间，单位 s
  int coins = 0;                // 己方剩余金币
  Point2D manual_point{};       // 手动指定目标点（minimap）
  int manual_key = 0;           // 手动按键
  int detect_color = 0;         // 红蓝方（编码待确认）

  // 建筑血量与经济（GameInfo + TeamInformation）
  int base_hp = 0;
  int our_outpost_hp = 0;
  int enemy_outpost_hp = 0;
  int enemy_base_hp = 0;
  bool can_rebuild_outpost = false;

  // 2027 前哨阵地控制状态（由 event_data bit 28-31 映射）。
  OutpostControl our_outpost_control = OutpostControl::kNotOwned;
  OutpostControl enemy_outpost_control = OutpostControl::kNotOwned;

  // 前哨站建筑归属：由 WorldModel 依据控制转换 / 重建事件维护。
  OutpostOwner our_outpost_owner = OutpostOwner::kUnknown;
  OutpostOwner enemy_outpost_owner = OutpostOwner::kUnknown;

  // 自身状态（SentryInfoOnline + SentryInfoOffline）
  int self_hp = 0;
  int self_ammo = 0;
  int cooling_value = 0;
  int heat_limit = 0;
  int current_heat = 0;
  int energy_ratio = 0;         // 底盘能量比例
  double gimbal_yaw_deg = 0.0;  // 测速模块朝向，deg，正北为 0
  int capacitor_capacity = 0;   // 电容容量百分比

  // 裁判协议位段解码结果（详见 referee_protocol.hpp）
  EventCode event{};
  SentryInfo1 info1{};
  SentryInfo2 info2{};
  SentryInfo3 info3{};
};

struct SelfState {
  TimePoint stamp{};
  bool valid = false;
  Point2D pose{};
  double vx = 0.0;
  double vy = 0.0;
  double wz = 0.0;

  // 下位机 IMU 姿态（四元数）。决策暂不使用，先保留。
  Quaternion imu{};
};

struct NavState {
  TimePoint stamp{};
  bool valid = false;
  Point2D pose{};
  std::optional<Point2D> current_goal;
  bool reached = false;
  bool failed = false;
};

struct EnemyState {
  TimePoint stamp{};
  bool valid = false;
  std::optional<Point2D> position;  // 当前锁定目标位置（SentryInfoOffline）
  bool target_valid = false;
  int target_armor_id = 0;
};

struct AllyRobot {
  int id = 0;
  Point2D pose{};
  int hp = 0;
};

// 前哨站最近一段时间的血量趋势，仅用于策略判断，不进入上行/下行协议。
struct OutpostTrend {
  int hp_delta_1s = 0;        // 最近 1 s 的血量变化；负值表示正在掉血
  bool under_attack = false;  // 最近 1.5 s 内是否观察到掉血
};

// 由 runtime 维护的交战状态：policy 只读，不自己保存计时器。
struct EngagementState {
  bool engaged = false;
  TimePoint last_target{};
  TimePoint last_shot{};
  TimePoint last_damage{};
};

// 运行时优势度：宏观项由 WorldModel 用当前基地/前哨/控制差计算，微观项
// 记录哨兵自身受损/阵亡，时间补偿项随比赛推进衰减；三者和经过一阶低通。
struct AdvantageState {
  double value = 0.0;
  double macro = 0.0;
  double micro = 0.0;
  double time_bonus = 0.0;
  bool valid = false;
};

// 哨兵自身血量安全度：越小越危险。宏观项为血量比例减去低弹惩罚，再加上
// 优势度的宏观 / 时间补偿项（优势时更敢打，劣势时更保守）；宏观项不重复
// 计入优势度的自身受击 micro。micro 项记录非线性受击密度（连续受击比分散
// 受击更危险），只在血量回满时清零；value 为 raw = clamp01(macro -
// micro_weight * micro) 经一阶低通后的结果。
struct HpSafety {
  double value = 0.0;
  double macro = 0.0;
  double micro = 0.0;
  bool valid = false;
};

struct WorldState {
  UpstreamState upstream;
  SelfState self;
  NavState nav;
  EnemyState enemy;
  std::vector<AllyRobot> allies;
  OutpostTrend our_outpost_trend;
  OutpostTrend enemy_outpost_trend;
  EngagementState engagement;
  AdvantageState advantage;
  HpSafety hp_safety;
  // 补给区免费发弹：已确认领取到的最高分钟批次（0 = 尚未领取）。
  // 与 entitled_minutes = floor(elapsed_s / 60) 比较，>= 表示当前累积批次都已领取。
  int supply_claimed_minutes = 0;
  TimePoint stamp{};
};

}  // namespace sentry_decision
