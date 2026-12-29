#include "sentry_decision_core/world_model.hpp"

#include <algorithm>
#include <cmath>

#include "sentry_decision_core/logging.hpp"

namespace sentry_decision {
namespace {

bool fresh(TimePoint stamp, TimePoint now, Duration timeout) {
  return now <= stamp + timeout;
}

constexpr Duration kEngagementClear{5000};

double control_score(OutpostControl control) {
  switch (control) {
    case OutpostControl::kOwnFull:
      return 1.0;
    case OutpostControl::kOwnTemporary:
      return 0.5;
    case OutpostControl::kNotOwned:
    default:
      return 0.0;
  }
}

}  // namespace

WorldModel::WorldModel(UpstreamSource& upstream, OdometrySource& odometry,
                       NavigationSink& navigation, WorldTimeouts timeouts,
                       AdvantageConfig advantage, HpSafetyConfig hp_safety)
    : upstream_(upstream),
      odometry_(odometry),
      navigation_(navigation),
      timeouts_(timeouts),
      advantage_config_(advantage),
      hp_safety_config_(hp_safety) {}

AdvantageConfig AdvantageConfig::from_config(const PolicyConfig& config) {
  AdvantageConfig result;
  result.prior = config.number("utility.advantage_prior").value_or(result.prior);
  result.base_weight = config.number("utility.advantage_base_weight").value_or(result.base_weight);
  result.outpost_weight =
      config.number("utility.advantage_outpost_weight").value_or(result.outpost_weight);
  result.control_weight =
      config.number("utility.advantage_control_weight").value_or(result.control_weight);
  result.max_hp = config.number("self.max_hp").value_or(result.max_hp);
  result.micro_recover_per_s =
      config.number("utility.advantage_micro_recover_per_s").value_or(result.micro_recover_per_s);
  result.micro_damage_scale =
      config.number("utility.advantage_micro_damage_scale").value_or(result.micro_damage_scale);
  result.micro_death_penalty =
      config.number("utility.advantage_micro_death_penalty").value_or(result.micro_death_penalty);
  result.time_bonus_initial =
      config.number("utility.advantage_time_bonus_initial").value_or(result.time_bonus_initial);
  result.time_bonus_decay_s =
      config.number("utility.advantage_time_bonus_decay_s").value_or(result.time_bonus_decay_s);
  result.time_bonus_exponent =
      config.number("utility.advantage_time_bonus_exponent").value_or(result.time_bonus_exponent);
  result.filter_tau_s =
      config.number("utility.advantage_filter_tau_s").value_or(result.filter_tau_s);
  return result;
}

HpSafetyConfig HpSafetyConfig::from_config(const PolicyConfig& config) {
  HpSafetyConfig result;
  result.max_hp = config.number("self.max_hp").value_or(result.max_hp);
  result.ammo_ref = config.number("hp_safety.ammo_ref").value_or(result.ammo_ref);
  result.ammo_weight = config.number("hp_safety.ammo_weight").value_or(result.ammo_weight);
  result.burst_tau_s = config.number("hp_safety.burst_tau_s").value_or(result.burst_tau_s);
  result.burst_gain = config.number("hp_safety.burst_gain").value_or(result.burst_gain);
  result.micro_weight = config.number("hp_safety.micro_weight").value_or(result.micro_weight);
  result.filter_tau_s = config.number("hp_safety.filter_tau_s").value_or(result.filter_tau_s);
  result.advantage_weight =
      config.number("hp_safety.advantage_weight").value_or(result.advantage_weight);
  return result;
}

void WorldModel::update_outpost_owner(OutpostOwner* owner, int* previous_hp, bool* pending,
                                      TimePoint* pending_at, int hp, OutpostControl control,
                                      TimePoint now) {
  // 前哨站不会回血；HP 上升只可能来自重建。按规则 5.6.1，重建只发生在
  // 「一方完全控制 -> 另一方完全控制」，因此归属反转。
  if (*previous_hp >= 0 && hp > *previous_hp) {
    switch (*owner) {
      case OutpostOwner::kOwn:
        *owner = OutpostOwner::kEnemy;
        break;
      case OutpostOwner::kEnemy:
        *owner = OutpostOwner::kOwn;
        break;
      case OutpostOwner::kUnknown:
      default:
        break;
    }
    *pending = true;
    *pending_at = now;
  }

  // 1 s 后若已经能看到 full 控制方，用它校正；kOwnTemporary 不校正，
  // 因为「我方临时控制」也可能对应敌方归属。
  if (*pending && now - *pending_at >= Duration{1000}) {
    if (control == OutpostControl::kOwnFull) {
      *owner = OutpostOwner::kOwn;
    } else if (control == OutpostControl::kNotOwned) {
      *owner = OutpostOwner::kEnemy;
    }
    *pending = false;
  }

  // full 控制是最强证据，随时校正。
  if (control == OutpostControl::kOwnFull) {
    *owner = OutpostOwner::kOwn;
  }
  *previous_hp = hp;
}

void WorldModel::update_outpost_trend(OutpostTrend* trend, int* last_hp, TimePoint* last_sample,
                                      TimePoint* last_damage, bool* initialized, int hp,
                                      TimePoint now) {
  if (!*initialized) {
    *initialized = true;
    *last_hp = hp;
    *last_sample = now;
    *last_damage = now - Duration{10000};
    trend->hp_delta_1s = 0;
    trend->under_attack = false;
    return;
  }

  const int delta = hp - *last_hp;
  if (now - *last_sample >= Duration{1000}) {
    trend->hp_delta_1s = delta;
    *last_hp = hp;
    *last_sample = now;
  }
  if (delta < 0) {
    *last_damage = now;
  }
  trend->under_attack = now - *last_damage < Duration{1500};
}

void WorldModel::update_engagement(EngagementState* engagement, TimePoint now, int hp, int ammo,
                                   bool firing_is_engagement) {
  if (!engagement_initialized_) {
    engagement_initialized_ = true;
    engaged_ = false;
    last_self_hp_ = hp;
    last_self_ammo_ = ammo;
    last_engagement_at_ = now - Duration{10000};
    *engagement = EngagementState{};
    return;
  }

  if (hp < last_self_hp_) {
    engagement->last_damage = now;
    last_engagement_at_ = now;
  }
  if (firing_is_engagement && ammo < last_self_ammo_) {
    // 只有非 Outpost 任务下的开火才算交战；拆前哨会扣弹，但不是与机器人交战。
    engagement->last_shot = now;
    last_engagement_at_ = now;
  }

  engaged_ = now - last_engagement_at_ < kEngagementClear;
  engagement->engaged = engaged_;
  last_self_hp_ = hp;
  last_self_ammo_ = ammo;
}

void WorldModel::update_advantage(AdvantageState* advantage, const UpstreamState& upstream,
                                  TimePoint now) {
  const double max_hp = std::max(1.0, advantage_config_.max_hp);
  const int hp = upstream.self_hp;
  const bool alive = hp > 0;
  bool first = false;
  if (!advantage_initialized_) {
    advantage_initialized_ = true;
    advantage_start_ = now;
    advantage_last_ = now;
    advantage_micro_ = 0.0;
    advantage_filtered_ = 0.0;
    last_advantage_hp_ = hp;
    advantage_alive_ = alive;
    first = true;
  }

  const double dt = std::max(0.0, std::chrono::duration<double>(now - advantage_last_).count());
  if (!first) {
    if (hp < last_advantage_hp_) {
      advantage_micro_ -= advantage_config_.micro_damage_scale *
                          static_cast<double>(last_advantage_hp_ - hp) / max_hp;
    }
    if (!alive && advantage_alive_) {
      advantage_micro_ -= advantage_config_.micro_death_penalty;
    }
    if (alive) {
      advantage_micro_ =
          std::min(0.0, advantage_micro_ + advantage_config_.micro_recover_per_s * dt);
    }
    advantage_micro_ = std::clamp(advantage_micro_, -1.0, 0.0);
  }

  const double base_diff = std::clamp(
      static_cast<double>(upstream.base_hp - upstream.enemy_base_hp) / 2000.0, -1.0, 1.0);
  const double outpost_diff = std::clamp(
      static_cast<double>(upstream.our_outpost_hp - upstream.enemy_outpost_hp) / 1000.0, -1.0, 1.0);
  const double control_diff =
      control_score(upstream.our_outpost_control) - control_score(upstream.enemy_outpost_control);
  const double macro = advantage_config_.prior + advantage_config_.base_weight * base_diff +
                       advantage_config_.outpost_weight * outpost_diff +
                       advantage_config_.control_weight * control_diff;

  const double elapsed =
      std::max(0.0, std::chrono::duration<double>(now - advantage_start_).count());
  const double decay = std::max(1.0, advantage_config_.time_bonus_decay_s);
  const double progress = std::clamp(elapsed / decay, 0.0, 1.0);
  const double exponent = std::max(0.01, advantage_config_.time_bonus_exponent);
  const double time_bonus =
      std::max(0.0, advantage_config_.time_bonus_initial * std::pow(1.0 - progress, exponent));

  const double raw = std::clamp(macro + advantage_micro_ + time_bonus, -1.0, 1.0);
  if (first) {
    advantage_filtered_ = raw;
  } else {
    const double tau = std::max(0.01, advantage_config_.filter_tau_s);
    const double alpha = 1.0 - std::exp(-dt / tau);
    advantage_filtered_ += alpha * (raw - advantage_filtered_);
  }
  advantage_filtered_ = std::clamp(advantage_filtered_, -1.0, 1.0);

  advantage->value = advantage_filtered_;
  advantage->macro = macro;
  advantage->micro = advantage_micro_;
  advantage->time_bonus = time_bonus;
  advantage->valid = true;
  advantage_last_ = now;
  last_advantage_hp_ = hp;
  advantage_alive_ = alive;
}

void WorldModel::update_hp_safety(HpSafety* hp_safety, const UpstreamState& upstream,
                                  const AdvantageState& advantage, TimePoint now) {
  const double max_hp = std::max(1.0, hp_safety_config_.max_hp);
  const int hp = upstream.self_hp;
  const int ammo = upstream.self_ammo;
  bool first = false;
  if (!hp_safety_initialized_) {
    hp_safety_initialized_ = true;
    hp_safety_last_ = now;
    hp_safety_recent_ = 0.0;
    hp_safety_micro_ = 0.0;
    hp_safety_filtered_ = 0.0;
    last_hp_safety_hp_ = hp;
    first = true;
  }

  const double dt = std::max(0.0, std::chrono::duration<double>(now - hp_safety_last_).count());
  if (!first) {
    // 短时受击密度无条件按时间衰减，代表“最近是否被连续命中”；
    // micro 不随时间恢复，只在血量回满时清零。
    const double burst_tau = std::max(0.01, hp_safety_config_.burst_tau_s);
    hp_safety_recent_ *= std::exp(-dt / burst_tau);
    if (hp >= 0 && hp < last_hp_safety_hp_) {
      const double drop = static_cast<double>(last_hp_safety_hp_ - hp) / max_hp;
      hp_safety_recent_ += drop;
      // 单次掉血也计入当前密度：同一拍掉血越多，下一拍的 burst 放大越明显。
      hp_safety_micro_ += drop * (1.0 + hp_safety_config_.burst_gain * hp_safety_recent_);
      hp_safety_micro_ = std::clamp(hp_safety_micro_, 0.0, 1.0);
    }
  }

  // 血量回满才清除受击记忆，阵亡/重生/部分回血都不清。
  if (hp >= static_cast<int>(max_hp)) {
    hp_safety_recent_ = 0.0;
    hp_safety_micro_ = 0.0;
  }

  const double hp_ratio = std::clamp(static_cast<double>(hp) / max_hp, 0.0, 1.0);
  const double ammo_ref = std::max(0.01, hp_safety_config_.ammo_ref);
  const double ammo_penalty =
      hp_safety_config_.ammo_weight *
      std::clamp((ammo_ref - static_cast<double>(ammo)) / ammo_ref, 0.0, 1.0);
  // 优势度只取宏观项与时间补偿项：优势度的 micro 本身来自哨兵掉血，
  // 若再并入会与这里的受击 micro 重复惩罚同一批伤害。
  double advantage_term = 0.0;
  if (advantage.valid) {
    advantage_term = std::clamp(advantage.macro + advantage.time_bonus, -1.0, 1.0);
  }
  const double macro = std::clamp(
      hp_ratio - ammo_penalty + hp_safety_config_.advantage_weight * advantage_term, 0.0, 1.0);
  const double raw =
      std::clamp(macro - hp_safety_config_.micro_weight * hp_safety_micro_, 0.0, 1.0);
  if (first || hp_safety_config_.filter_tau_s <= 0.0) {
    hp_safety_filtered_ = raw;
  } else {
    const double alpha = 1.0 - std::exp(-dt / hp_safety_config_.filter_tau_s);
    hp_safety_filtered_ += alpha * (raw - hp_safety_filtered_);
  }
  hp_safety_filtered_ = std::clamp(hp_safety_filtered_, 0.0, 1.0);

  hp_safety->value = hp_safety_filtered_;
  hp_safety->macro = macro;
  hp_safety->micro = hp_safety_micro_;
  hp_safety->valid = true;
  hp_safety_last_ = now;
  last_hp_safety_hp_ = hp;
}

WorldState WorldModel::snapshot(TimePoint now, bool firing_is_engagement) {
  WorldState state;
  state.stamp = now;

  UpstreamState upstream;
  const bool has_upstream = upstream_.upstream(&upstream);
  upstream.valid = has_upstream && upstream.valid && fresh(upstream.stamp, now, timeouts_.upstream);
  state.upstream = upstream;
  if (!upstream.valid || upstream.game_status != GameStatus::kRunning) {
    our_outpost_owner_ = OutpostOwner::kOwn;
    enemy_outpost_owner_ = OutpostOwner::kEnemy;
    previous_our_outpost_hp_ = -1;
    previous_enemy_outpost_hp_ = -1;
    our_rebuild_pending_ = false;
    enemy_rebuild_pending_ = false;
    our_trend_initialized_ = false;
    enemy_trend_initialized_ = false;
    engagement_initialized_ = false;
    engaged_ = false;
    last_engagement_at_ = now - Duration{10000};
    advantage_initialized_ = false;
    advantage_micro_ = 0.0;
    advantage_filtered_ = 0.0;
    hp_safety_initialized_ = false;
    hp_safety_recent_ = 0.0;
    hp_safety_micro_ = 0.0;
    hp_safety_filtered_ = 0.0;
    state.our_outpost_trend = OutpostTrend{};
    state.enemy_outpost_trend = OutpostTrend{};
    state.engagement = EngagementState{};
    state.advantage = AdvantageState{};
    state.hp_safety = HpSafety{};
  } else {
    update_outpost_owner(&our_outpost_owner_, &previous_our_outpost_hp_, &our_rebuild_pending_,
                         &our_rebuild_at_, upstream.our_outpost_hp, upstream.our_outpost_control,
                         now);
    update_outpost_owner(&enemy_outpost_owner_, &previous_enemy_outpost_hp_,
                         &enemy_rebuild_pending_, &enemy_rebuild_at_, upstream.enemy_outpost_hp,
                         upstream.enemy_outpost_control, now);
    update_outpost_trend(&state.our_outpost_trend, &last_our_trend_hp_, &last_our_trend_sample_,
                         &last_our_damage_at_, &our_trend_initialized_, upstream.our_outpost_hp,
                         now);
    update_outpost_trend(&state.enemy_outpost_trend, &last_enemy_trend_hp_,
                         &last_enemy_trend_sample_, &last_enemy_damage_at_,
                         &enemy_trend_initialized_, upstream.enemy_outpost_hp, now);
    update_engagement(&state.engagement, now, upstream.self_hp, upstream.self_ammo,
                      firing_is_engagement);
    update_advantage(&state.advantage, upstream, now);
    update_hp_safety(&state.hp_safety, upstream, state.advantage, now);
  }
  state.upstream.our_outpost_owner = our_outpost_owner_;
  state.upstream.enemy_outpost_owner = enemy_outpost_owner_;
  if (upstream_was_valid_ != upstream.valid) {
    if (upstream.valid) {
      SD_LOG_ACT("world_model", "upstream data recovered");
    } else {
      SD_LOG_WARN("world_model", "upstream data stale");
    }
    upstream_was_valid_ = upstream.valid;
  }

  SelfState self;
  const bool has_odometry = odometry_.odometry(&self);
  self.valid = has_odometry && self.valid && fresh(self.stamp, now, timeouts_.odometry);
  state.self = self;
  if (odometry_was_valid_ != self.valid) {
    if (self.valid) {
      SD_LOG_ACT("world_model", "odometry recovered");
    } else {
      SD_LOG_WARN("world_model", "odometry stale");
    }
    odometry_was_valid_ = self.valid;
  }

  NavState nav = navigation_.status();
  nav.valid = nav.valid && fresh(nav.stamp, now, timeouts_.navigation);
  state.nav = nav;
  if (navigation_was_valid_ != nav.valid) {
    if (nav.valid) {
      SD_LOG_ACT("world_model", "navigation state recovered");
    } else {
      SD_LOG_WARN("world_model", "navigation state stale");
    }
    navigation_was_valid_ = nav.valid;
  }

  return state;
}

}  // namespace sentry_decision
