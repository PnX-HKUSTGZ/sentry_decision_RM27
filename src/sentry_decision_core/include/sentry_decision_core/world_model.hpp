#pragma once

#include "sentry_decision_core/config.hpp"
#include "sentry_decision_core/io.hpp"
#include "sentry_decision_core/world_state.hpp"

namespace sentry_decision {

// 输入超时阈值；由 config/policies/<POLICY>.yaml 的 timeouts 段提供，源码不设默认值。
struct WorldTimeouts {
  Duration upstream;
  Duration odometry;
  Duration navigation;
};

// 优势度运行时参数。宏观项权重来自 policy 配置；微观项和时间项是 2027
// 哨兵特化项，不依赖 policy 内部状态。
struct AdvantageConfig {
  double prior = 0.25;
  double base_weight = 0.35;
  double outpost_weight = 0.35;
  double control_weight = 0.15;
  double max_hp = 400.0;
  double micro_recover_per_s = 0.02;
  double micro_damage_scale = 1.0;
  double micro_death_penalty = 0.5;
  double time_bonus_initial = 0.25;
  double time_bonus_decay_s = 300.0;
  double time_bonus_exponent = 1.0;
  double filter_tau_s = 1.0;

  static AdvantageConfig from_config(const PolicyConfig& config);
};

// 血量安全度运行时参数。宏观项含低弹惩罚，微观项为突发受击记忆，
// 参数由 config/policies/<POLICY>.yaml 的 hp_safety 段提供。
struct HpSafetyConfig {
  double max_hp = 400.0;
  double ammo_ref = 100.0;
  double ammo_weight = 0.35;
  double burst_tau_s = 1.0;
  double burst_gain = 8.0;
  double micro_weight = 0.5;
  double filter_tau_s = 0.75;
  // 优势度（macro + time_bonus）对安全度的加权；优势时提高安全度。
  double advantage_weight = 0.4;

  static HpSafetyConfig from_config(const PolicyConfig& config);
};

// 信念层：从输入源取原始值，判定新鲜度，组装 WorldState。
// 纯逻辑，不依赖 ROS，可用假实现单测；有效性变化时记录日志。
class WorldModel {
 public:
  WorldModel(UpstreamSource& upstream, OdometrySource& odometry, NavigationSink& navigation,
             WorldTimeouts timeouts, AdvantageConfig advantage = {},
             HpSafetyConfig hp_safety = {});

  // firing_is_engagement=false 时，弹药减少不视为交战（例如 Outpost 任务正在拆前哨）。
  WorldState snapshot(TimePoint now, bool firing_is_engagement = true);

 private:
  void update_outpost_owner(OutpostOwner* owner, int* previous_hp, bool* pending,
                            TimePoint* pending_at, int hp, OutpostControl control, TimePoint now);
  void update_outpost_trend(OutpostTrend* trend, int* last_hp, TimePoint* last_sample,
                            TimePoint* last_damage, bool* initialized, int hp, TimePoint now);
  void update_engagement(EngagementState* engagement, TimePoint now, int hp, int ammo,
                         bool firing_is_engagement);
  void update_advantage(AdvantageState* advantage, const UpstreamState& upstream, TimePoint now);
  void update_hp_safety(HpSafety* hp_safety, const UpstreamState& upstream,
                        const AdvantageState& advantage, TimePoint now);

  UpstreamSource& upstream_;
  OdometrySource& odometry_;
  NavigationSink& navigation_;
  WorldTimeouts timeouts_;
  AdvantageConfig advantage_config_;
  HpSafetyConfig hp_safety_config_;
  bool upstream_was_valid_ = true;
  bool odometry_was_valid_ = true;
  bool navigation_was_valid_ = true;

  // 前哨站建筑归属 belief：开局己方半场归己方、敌方半场归敌方；
  // 血量上升视为重建，归属反转到「另一方」，1 s 后用 full 控制方校正。
  OutpostOwner our_outpost_owner_ = OutpostOwner::kOwn;
  OutpostOwner enemy_outpost_owner_ = OutpostOwner::kEnemy;
  int previous_our_outpost_hp_ = -1;
  int previous_enemy_outpost_hp_ = -1;
  bool our_rebuild_pending_ = false;
  bool enemy_rebuild_pending_ = false;
  TimePoint our_rebuild_at_{};
  TimePoint enemy_rebuild_at_{};

  // 前哨站血量趋势：1 s 差分 + 最近受击时间；只服务策略，不进协议。
  bool our_trend_initialized_ = false;
  bool enemy_trend_initialized_ = false;
  int last_our_trend_hp_ = 0;
  int last_enemy_trend_hp_ = 0;
  TimePoint last_our_trend_sample_{};
  TimePoint last_enemy_trend_sample_{};
  TimePoint last_our_damage_at_{};
  TimePoint last_enemy_damage_at_{};

  // 交战状态：只由 runtime 维护。受击一定算；开火仅在非 Outpost 任务下算。
  bool engagement_initialized_ = false;
  bool engaged_ = false;
  int last_self_hp_ = 0;
  int last_self_ammo_ = 0;
  TimePoint last_engagement_at_{};

  // 优势度运行时状态。
  bool advantage_initialized_ = false;
  bool advantage_alive_ = true;
  int last_advantage_hp_ = 0;
  double advantage_micro_ = 0.0;
  double advantage_filtered_ = 0.0;
  TimePoint advantage_start_{};
  TimePoint advantage_last_{};

  // 血量安全度运行时状态。
  bool hp_safety_initialized_ = false;
  int last_hp_safety_hp_ = 0;
  double hp_safety_recent_ = 0.0;
  double hp_safety_micro_ = 0.0;
  double hp_safety_filtered_ = 0.0;
  TimePoint hp_safety_last_{};
};

}  // namespace sentry_decision
