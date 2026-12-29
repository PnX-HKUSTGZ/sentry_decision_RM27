#include "sentry_decision_core/utility_task_policy.hpp"

#include <algorithm>
#include <cmath>
#include <sstream>
#include <string>
#include <string_view>

#include "sentry_decision_core/points_2027.hpp"

namespace sentry_decision {
namespace {

constexpr double kOutpostMaxHp = 1000.0;
// 高地范围内前哨站增益点相对基地的少量优先（同一片区域）；
// 真正的取舍仍由补给打分（免费批次 / 本地买弹）决定。
constexpr double kAreaHealPriorityBonus = 2.0;
// 已站在基地补给区且确有补弹需求时，必须留在这里完成兑换/领取；
// 否则低弹分支会为了“继续占点”直接离开，ResourceController 来不及买弹。
constexpr double kBaseRecoveryPriorityBonus = 10.0;
// 未领取的基地免费发弹按批计入补给分，最多计 4 批，避免早期多批无限放大。
constexpr int kFreeBatchScoreCap = 4;
// 与 ResourceController 一致的 17mm 兑换约束：全队上限 1000，单次最小单位 10。
constexpr int kTeamAmmoExchangeCap = 1000;
constexpr int kAmmoExchangeUnit = 10;
constexpr Duration kNavigateTimeout{30000};

std::string point_name(std::string_view name) {
  return std::string(name);
}

int outpost_hp(const WorldState& world, Side side) {
  return side == Side::kOwn ? world.upstream.our_outpost_hp : world.upstream.enemy_outpost_hp;
}

OutpostControl outpost_control(const WorldState& world, Side side) {
  return side == Side::kOwn ? world.upstream.our_outpost_control
                            : world.upstream.enemy_outpost_control;
}

OutpostOwner outpost_owner(const WorldState& world, Side side) {
  return side == Side::kOwn ? world.upstream.our_outpost_owner : world.upstream.enemy_outpost_owner;
}

double clamp01(double value) {
  return std::max(0.0, std::min(1.0, value));
}

double clamp_value(double value, double low, double high) {
  return std::max(low, std::min(high, value));
}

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

UtilityTaskPolicy::UtilityTaskPolicy(const PolicyConfig& config) : config_(config) {
  if (const auto value = config_.number("utility.safe_hp_ratio")) {
    safe_hp_ratio_ = clamp01(*value);
  }
  if (const auto value = config_.number("utility.low_hp_ratio")) {
    low_hp_ratio_ = clamp01(*value);
  }
  if (const auto value = config_.number("utility.critical_hp_ratio")) {
    critical_hp_ratio_ = clamp01(*value);
  }
  if (const auto value = config_.number("utility.attack_radius")) {
    attack_radius_ = std::max(0.1, *value);
  }
  if (const auto value = config_.number("utility.travel_weight")) {
    travel_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.switch_penalty")) {
    switch_penalty_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.continue_bonus")) {
    continue_bonus_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.last_call_bonus")) {
    last_call_bonus_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.outpost_attack_after_s")) {
    outpost_attack_after_s_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.outpost_early_penalty")) {
    outpost_early_penalty_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.outpost_early_distance_min")) {
    outpost_early_distance_min_ = std::max(0.05, *value);
  }
  if (const auto value = config_.number("utility.outpost_calm_bonus")) {
    outpost_calm_bonus_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.outpost_low_hp_bonus")) {
    outpost_low_hp_bonus_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.outpost_low_hp_ratio")) {
    outpost_low_hp_ratio_ = clamp01(*value);
  }
  if (const auto value = config_.number("utility.advantage_prior")) {
    advantage_prior_ = std::max(-1.0, std::min(1.0, *value));
  }
  if (const auto value = config_.number("utility.advantage_base_weight")) {
    advantage_base_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.advantage_outpost_weight")) {
    advantage_outpost_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.advantage_control_weight")) {
    advantage_control_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.strike_hold_bonus")) {
    strike_hold_bonus_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.gain_hold_bonus")) {
    gain_hold_bonus_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.engaged_scan_bonus")) {
    engaged_scan_bonus_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.strike_low_hp_penalty")) {
    strike_low_hp_penalty_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.strike_low_ammo_penalty")) {
    strike_low_ammo_penalty_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.safety_consider")) {
    safety_consider_ = clamp01(*value);
  }
  if (const auto value = config_.number("utility.safety_critical")) {
    safety_critical_ = clamp01(*value);
  }
  if (const auto value = config_.number("utility.safety_weight")) {
    safety_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.safety_risk_weight")) {
    safety_risk_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.base_free_batch_weight")) {
    base_free_batch_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.buff_local_buy_weight")) {
    buff_local_buy_weight_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.buff_local_buy_batch_discount")) {
    buff_local_buy_batch_discount_ = std::max(0.0, *value);
  }
  if (const auto value = config_.number("utility.own_half_return_ammo_weight")) {
    own_half_return_ammo_weight_ = std::max(0.0, *value);
  }

  // 点位战略权重：默认 0，生产 profile 显式启用。
  point_weight_ = {
      {point_name(points2027::kOwnBaseSupply), 0.0},
      {point_name(points2027::kOwnOutpostBuff), 0.0},
      {point_name(points2027::kEnemyOutpostBuff), 0.0},
      {point_name(points2027::kOwnOutpostSide), 0.0},
      {point_name(points2027::kOwnOutpostOpposite), 0.0},
      {point_name(points2027::kOwnOutpostFront), 0.0},
      {point_name(points2027::kEnemyOutpostSide), 0.0},
      {point_name(points2027::kEnemyOutpostFront), 0.0},
  };
  for (auto& [name, weight] : point_weight_) {
    if (const auto value = config_.number("utility.point_weight." + name)) {
      weight = *value;
    }
  }
}

bool UtilityTaskPolicy::valid_point(const std::string& name) const {
  return config_.find_point(name) != nullptr;
}

double UtilityTaskPolicy::distance_to(const WorldState& world, const std::string& name) const {
  const Point2D* point = config_.find_point(name);
  if (point == nullptr || !world.self.valid) {
    return 1.0e6;
  }
  return std::hypot(world.self.pose.x - point->x, world.self.pose.y - point->y);
}

double UtilityTaskPolicy::travel_cost(const WorldState& world, const std::string& name) const {
  return distance_to(world, name) * travel_weight_;
}

double UtilityTaskPolicy::point_weight(const std::string& name) const {
  const auto it = point_weight_.find(name);
  return it == point_weight_.end() ? 0.0 : it->second;
}

bool UtilityTaskPolicy::at_point(const WorldState& world, const std::string& name,
                                 double radius) const {
  return distance_to(world, name) <= radius;
}

bool UtilityTaskPolicy::inside_area(const WorldState& world, const std::string& name) const {
  const auto radius = config_.point_radius.find(name);
  return radius != config_.point_radius.end() && radius->second > 0.0 &&
         at_point(world, name, radius->second);
}

bool UtilityTaskPolicy::near_any_strike(const WorldState& world, Side side) const {
  const std::string prefix = side == Side::kOwn ? "own_outpost_" : "enemy_outpost_";
  return at_point(world, prefix + "front", attack_radius_) ||
         at_point(world, prefix + "side", attack_radius_) ||
         at_point(world, prefix + "opposite", attack_radius_);
}

double UtilityTaskPolicy::nearest_strike_distance(const WorldState& world, Side side) const {
  const std::string prefix = side == Side::kOwn ? "own_outpost_" : "enemy_outpost_";
  return std::min({distance_to(world, prefix + "front"), distance_to(world, prefix + "side"),
                   distance_to(world, prefix + "opposite")});
}

bool UtilityTaskPolicy::is_highland(const std::string& name) const {
  return name == point_name(points2027::kOwnOutpostSide) ||
         name == point_name(points2027::kEnemyOutpostSide) ||
         name == point_name(points2027::kOwnOutpostOpposite);
}

bool UtilityTaskPolicy::is_buff(const std::string& name) const {
  return name == point_name(points2027::kOwnOutpostBuff) ||
         name == point_name(points2027::kEnemyOutpostBuff);
}

bool UtilityTaskPolicy::is_gain_point(const std::string& name) const {
  return is_buff(name) || is_highland(name) || name == point_name(points2027::kOwnBaseSupply);
}

bool UtilityTaskPolicy::free_supply_ammo_pending(const WorldState& world) const {
  return unclaimed_supply_batches(world) > 0;
}

double UtilityTaskPolicy::soft_low_ammo() const {
  if (const auto value = config_.number("nav.ammo_soft_low")) {
    return std::max(0.0, *value);
  }
  // 旧配置只写 nav.low_ammo 时沿用原来的打分尺度（2×low_ammo）。
  return std::max(0.0, 2.0 * config_.number("nav.low_ammo").value_or(50.0));
}

double UtilityTaskPolicy::ammo_pressure(const WorldState& world) const {
  const double soft = soft_low_ammo();
  if (soft <= 0.0) {
    return 0.0;
  }
  return clamp01((soft - static_cast<double>(world.upstream.self_ammo)) / soft);
}

int UtilityTaskPolicy::unclaimed_supply_batches(const WorldState& world) const {
  const auto duration = config_.number("match.duration_s");
  if (!duration.has_value()) {
    return 0;
  }
  const int elapsed =
      std::max(0, static_cast<int>(duration.value()) - world.upstream.game_time_remaining);
  return std::max(0, elapsed / 60 - world.supply_claimed_minutes);
}

bool UtilityTaskPolicy::self_needs_heal(const WorldState& world) const {
  const int max_hp = static_cast<int>(config_.number("self.max_hp").value_or(400.0));
  const int retreat_hp = static_cast<int>(config_.number("nav.retreat_hp").value_or(100.0));
  const bool hp_not_full = world.upstream.self_hp < max_hp;
  return hp_not_full &&
         (world.upstream.self_hp <= retreat_hp || self_safety(world) < safety_consider_);
}

bool UtilityTaskPolicy::in_own_half(const WorldState& world) const {
  const Point2D* own = config_.find_point(point_name(points2027::kOwnOutpostBuff));
  const Point2D* enemy = config_.find_point(point_name(points2027::kEnemyOutpostBuff));
  if (own == nullptr || enemy == nullptr || !world.self.valid) {
    return true;  // 无法判断半场时退化到旧的低弹回基地行为
  }
  // 双方前哨增益点的中点近似场地中心线；具体己方在左还是右由 own 点决定，
  // 这样 map 坐标与 Arena 坐标、以及单测里的镜像点位都能正确判断。
  const double boundary_x = 0.5 * (own->x + enemy->x);
  const bool own_is_left = own->x <= boundary_x;
  return own_is_left ? world.self.pose.x <= boundary_x : world.self.pose.x >= boundary_x;
}

bool UtilityTaskPolicy::can_buy_local_ammo(const WorldState& world) const {
  const double reserve = config_.number("resource.reserve_coins").value_or(0.0);
  if (static_cast<double>(world.upstream.coins) - reserve < kAmmoExchangeUnit) {
    return false;
  }
  const int match_cap =
      std::max(0, static_cast<int>(config_.number("resource.match_cap").value_or(300.0)));
  const int cap = std::min(match_cap, kTeamAmmoExchangeCap);
  return cap - world.upstream.info1.ammo_exchanged_local >= kAmmoExchangeUnit;
}

double UtilityTaskPolicy::self_safety(const WorldState& world) const {
  if (world.hp_safety.valid) {
    return clamp01(world.hp_safety.value);
  }
  const int max_hp = static_cast<int>(config_.number("self.max_hp").value_or(400.0));
  return clamp01(static_cast<double>(world.upstream.self_hp) / std::max(1, max_hp));
}

double UtilityTaskPolicy::self_safety_need(const WorldState& world) const {
  return clamp01(1.0 - self_safety(world));
}

double UtilityTaskPolicy::self_safety_danger(const WorldState& world) const {
  if (safety_consider_ <= 0.0) {
    return 0.0;
  }
  return clamp01((safety_consider_ - self_safety(world)) / safety_consider_);
}

double UtilityTaskPolicy::outpost_hp_ratio(int hp) const {
  return clamp01(static_cast<double>(hp) / kOutpostMaxHp);
}

UtilityTaskPolicy::Context UtilityTaskPolicy::make_context(const WorldState& world) const {
  Context context;
  const auto& up = world.upstream;

  context.own_full = up.our_outpost_control == OutpostControl::kOwnFull;
  context.own_temp = up.our_outpost_control == OutpostControl::kOwnTemporary;
  context.own_lost = up.our_outpost_control == OutpostControl::kNotOwned;
  context.enemy_full = up.enemy_outpost_control == OutpostControl::kOwnFull;
  context.enemy_temp = up.enemy_outpost_control == OutpostControl::kOwnTemporary;
  context.enemy_lost = up.enemy_outpost_control == OutpostControl::kNotOwned;
  context.own_alive = up.our_outpost_hp > 0;
  context.enemy_alive = up.enemy_outpost_hp > 0;
  context.own_under_attack = world.our_outpost_trend.under_attack;
  context.enemy_under_attack = world.enemy_outpost_trend.under_attack;
  context.own_hp_ratio = outpost_hp_ratio(up.our_outpost_hp);
  context.enemy_hp_ratio = outpost_hp_ratio(up.enemy_outpost_hp);

  context.own_risk = 0.0;
  if (!context.own_full) {
    context.own_risk += context.own_lost ? 1.0 : 0.75;
  }
  if (context.own_under_attack) {
    context.own_risk += 0.45;
  }
  if (context.own_alive && context.own_hp_ratio < low_hp_ratio_) {
    context.own_risk += (low_hp_ratio_ - context.own_hp_ratio) * 1.5;
  }
  if (!context.own_alive) {
    context.own_risk += 0.25;
  }
  context.own_risk = std::min(1.8, context.own_risk);

  context.own_hold = 0.0;
  if (up.our_outpost_owner == OutpostOwner::kOwn && (context.own_full || context.own_temp)) {
    context.own_hold = context.own_full ? 1.0 : 0.7;
  }
  context.enemy_hold = 0.0;
  if (up.enemy_outpost_owner == OutpostOwner::kOwn && (context.enemy_full || context.enemy_temp)) {
    context.enemy_hold = context.enemy_full ? 1.15 : 0.8;
  }

  context.own_attack = 0.0;
  // 己方前哨不再完全由我方控制（无论归属是否已经翻转）都需要回防/争夺；
  // 只按 owner 判断会漏掉「仍归我方、但已掉到临时控制」的情况。
  if (context.own_alive && (up.our_outpost_owner == OutpostOwner::kEnemy || !context.own_full)) {
    context.own_attack = 1.0;
    if (context.own_temp) {
      context.own_attack += 0.5;
    } else if (context.own_lost) {
      context.own_attack += 0.35;
    }
    context.own_attack += (1.0 - context.own_hp_ratio) * 0.5;
  }
  // 敌方前哨站已被击毁但归属仍是敌方：需要去增益点把控制拿回来/守住。
  context.enemy_convert = 0.0;
  if (up.enemy_outpost_owner == OutpostOwner::kEnemy && !context.enemy_alive &&
      up.enemy_outpost_control != OutpostControl::kOwnFull) {
    context.enemy_convert = up.enemy_outpost_control == OutpostControl::kOwnTemporary ? 1.2 : 1.0;
  }

  context.enemy_attack = 0.0;
  if (up.enemy_outpost_owner == OutpostOwner::kEnemy && context.enemy_alive) {
    context.enemy_attack = 1.0;
    if (context.enemy_temp) {
      context.enemy_attack += 0.5;
    } else if (context.enemy_lost) {
      context.enemy_attack += 0.35;
    }
    context.enemy_attack += (1.0 - context.enemy_hp_ratio) * 0.5;
  }
  context.engaged = world.engagement.engaged;
  const double base_diff =
      clamp_value(static_cast<double>(up.base_hp - up.enemy_base_hp) / 2000.0, -1.0, 1.0);
  const double outpost_diff =
      clamp_value(static_cast<double>(up.our_outpost_hp - up.enemy_outpost_hp) / 1000.0, -1.0, 1.0);
  const double control_diff =
      control_score(up.our_outpost_control) - control_score(up.enemy_outpost_control);
  // 真实运行时由 WorldModel 维护带微观/时间项和滤波的优势度；测试里直接用
  // 手写 WorldState 时退回宏观项，避免每个用例都要构造完整的 runtime 历史。
  context.advantage = world.advantage.valid
                          ? world.advantage.value
                          : clamp_value(advantage_prior_ + advantage_base_weight_ * base_diff +
                                            advantage_outpost_weight_ * outpost_diff +
                                            advantage_control_weight_ * control_diff,
                                        -1.0, 1.0);
  return context;
}

double UtilityTaskPolicy::score_navigate(const WorldState& world, const Context& context,
                                         const std::string& point, const TaskCall& /*call*/) const {
  const auto& up = world.upstream;
  const int max_hp = static_cast<int>(config_.number("self.max_hp").value_or(400.0));
  const double hp_need = clamp01(1.0 - static_cast<double>(up.self_hp) / std::max(1, max_hp));
  double value = 0.0;

  if (point == point_name(points2027::kOwnBaseSupply)) {
    // 仅在“敌方半场安全不回撤”之外使用：己方半场安全低弹时回基地补给。
    const double pressure = ammo_pressure(world);
    const int batches = std::min(unclaimed_supply_batches(world), kFreeBatchScoreCap);
    const double ammo_need = own_half_return_ammo_weight_ * pressure +
                             base_free_batch_weight_ * pressure * static_cast<double>(batches);
    value = ammo_need + safety_weight_ * self_safety_need(world);
  } else if (point == point_name(points2027::kOwnOutpostBuff)) {
    if (context.own_full && context.own_alive) {
      value = 1.4 * context.own_hold + 1.0 * context.own_risk + 0.5 * hp_need + 0.4;
    } else {
      // buff 失效时，去高地比去 buff 更有意义。
      value = 0.2 + 0.5 * context.own_risk;
    }
  } else if (point == point_name(points2027::kEnemyOutpostBuff)) {
    if (context.enemy_full && context.enemy_alive) {
      value = 1.8 * context.enemy_hold + 0.5 * context.enemy_attack + 0.4 * hp_need;
    } else {
      value = 0.2 + 0.6 * context.enemy_attack;
    }
  } else if (point == point_name(points2027::kOwnOutpostSide) ||
             point == point_name(points2027::kOwnOutpostOpposite)) {
    // 己方完全控制且存活时，buff 是默认防守锚点；高地只在需要争夺/恢复控制时优先。
    value = context.own_full && context.own_alive
                ? 1.0 * context.own_risk + 0.3
                : 3.4 * context.own_risk + 1.4 * context.own_attack + 0.5;
  } else if (point == point_name(points2027::kOwnOutpostFront)) {
    value = context.own_attack > 0.0 ? 0.8 * context.own_attack : 0.15;
  } else if (point == point_name(points2027::kEnemyOutpostSide)) {
    if (context.enemy_attack > 0.0) {
      value = 1.8 * context.enemy_attack + 0.6 * context.enemy_hold + 0.3;
    } else if (context.enemy_convert > 0.0) {
      value = 2.1 * context.enemy_convert + 0.3;
    } else {
      value = 1.4 * context.enemy_hold + 0.25;
    }
  } else if (point == point_name(points2027::kEnemyOutpostFront)) {
    value = context.enemy_attack > 0.0 ? 0.75 * context.enemy_attack : 0.15;
  } else {
    return -1.0e6;
  }

  // 已经在同一块高地增益区时，去区内另一个点的“到达价值”已经兑现，不再重复计入；
  // 否则它会在到点那一拍压过真正的到点任务（Outpost / Scan），造成 1–2 s 来回换点。
  const bool at_own_highland = at_point(world, point_name(points2027::kOwnOutpostSide), 0.5) ||
                               at_point(world, point_name(points2027::kOwnOutpostOpposite), 0.5);
  const bool at_enemy_highland = at_point(world, point_name(points2027::kEnemyOutpostSide), 0.5);
  const bool target_own_highland = point == point_name(points2027::kOwnOutpostSide) ||
                                   point == point_name(points2027::kOwnOutpostOpposite);
  const bool target_enemy_highland = point == point_name(points2027::kEnemyOutpostSide);
  if ((at_own_highland && target_own_highland) || (at_enemy_highland && target_enemy_highland)) {
    value *= 0.25;
  }

  // 己方半场有风险时，不要过度深入敌方半场。
  const bool enemy_half = point.rfind("enemy_", 0) == 0;
  if (enemy_half) {
    value -= 0.7 * context.own_risk;
    value -= safety_risk_weight_ * self_safety_danger(world);
  }
  value -= travel_cost(world, point);
  value += context.advantage * point_weight(point);
  return value;
}

double UtilityTaskPolicy::score_heal(const WorldState& world, const Context& context,
                                     const std::string& point, const TaskCall& /*call*/) const {
  const auto& up = world.upstream;
  const int max_hp = static_cast<int>(config_.number("self.max_hp").value_or(400.0));
  const double hp_need = clamp01(1.0 - static_cast<double>(up.self_hp) / std::max(1, max_hp));
  const double safety_need = self_safety_need(world);
  // 危险状态下的补给偏好：基地免费批次按弹药压力加分；前哨增益点本地
  // 买弹也按压力加分，但免费批次越多吸引力越低（不做硬跳过）。
  const double pressure = ammo_pressure(world);
  const int batches = std::min(unclaimed_supply_batches(world), kFreeBatchScoreCap);
  const double base_free_batch_value = base_free_batch_weight_ * pressure * batches;
  const bool can_buy = can_buy_local_ammo(world);
  const double local_buy_value =
      buff_local_buy_weight_ * pressure * (can_buy ? 1.0 : 0.0) /
      (1.0 + buff_local_buy_batch_discount_ * static_cast<double>(batches));

  if (point == point_name(points2027::kOwnBaseSupply)) {
    double value = 2.4 * safety_weight_ * safety_need + 0.2 + base_free_batch_value;
    // 极低血时先回基地；普通低血可以和前哨站增益点比较距离后再决定。
    value += 3.0 * clamp01((hp_need - 0.75) / 0.25);
    return value - travel_cost(world, point);
  }
  if (point == point_name(points2027::kOwnOutpostBuff)) {
    return 2.0 * safety_weight_ * safety_need + 1.2 * context.own_hold + 0.4 * context.own_risk +
           local_buy_value - travel_cost(world, point);
  }
  if (point == point_name(points2027::kEnemyOutpostBuff)) {
    return 1.6 * safety_weight_ * safety_need + 1.2 * context.enemy_hold +
           0.2 * context.enemy_attack - 0.8 * context.own_risk + local_buy_value -
           travel_cost(world, point);
  }
  return -1.0e6;
}

double UtilityTaskPolicy::score_outpost(const WorldState& world, const Context& context, Side side,
                                        const TaskCall& /*call*/) const {
  const auto& up = world.upstream;
  const int hp = outpost_hp(world, side);
  const auto control = outpost_control(world, side);
  const auto owner = outpost_owner(world, side);
  const double hp_ratio = outpost_hp_ratio(hp);
  if (owner != OutpostOwner::kEnemy || hp <= 0) {
    return -1.0e6;
  }
  if (!near_any_strike(world, side)) {
    return -1.0e6;
  }

  const double attack = side == Side::kOwn ? context.own_attack : context.enemy_attack;
  double value = 2.5 * attack + 0.8 * (1.0 - hp_ratio);
  if (side == Side::kEnemy) {
    value += 0.35;  // 敌方基地暴露
    // 己方半场有风险时，优先回防，不为了敌方前哨继续深入。
    value -= 1.8 * context.own_risk;
  } else {
    value += 0.4 * context.own_risk;
  }

  // 高地能同时占点；front 只适合收尾。
  const std::string prefix = side == Side::kOwn ? "own_outpost_" : "enemy_outpost_";
  const bool need_capture = control != OutpostControl::kOwnFull;
  const bool at_highland = at_point(world, prefix + "side", attack_radius_) ||
                           at_point(world, prefix + "opposite", attack_radius_);
  const bool at_front = at_point(world, prefix + "front", attack_radius_);
  if (at_highland) {
    value += need_capture ? 0.55 : 0.25;
    // 已经站到打击位：优先开火，而不是在同区再换一个导航点。
    value += strike_hold_bonus_;
    // 与 Scan 共用同一个“已在增益区”的驻留加成，避免同位置 Scan 反而压过 Outpost。
    // 己方前哨不在完全控制时，回防优先，不拿这个驻留加成。
    if (context.own_full) {
      value += gain_hold_bonus_;
    }
  }
  if (at_front) {
    // front 只适合收尾；满血/高血量且需要占点时，优先转到高地。
    if (need_capture) {
      value -= hp_ratio > 0.35 ? 1.2 : 0.2;
    } else {
      value += 0.2;
    }
  }
  value -= strike_low_hp_penalty_ * self_safety_danger(world);
  value -= strike_low_ammo_penalty_ * ammo_pressure(world);
  if (side == Side::kEnemy) {
    const int duration = static_cast<int>(config_.number("match.duration_s").value_or(420.0));
    const int elapsed = std::max(0, duration - up.game_time_remaining);
    if (static_cast<double>(elapsed) < outpost_attack_after_s_) {
      // 早段惩罚按到目标前哨的剩余距离衰减：离得越远惩罚越小，避免用一个
      // 固定的大负数把早期前哨行为整体压死。
      const double d = std::max(outpost_early_distance_min_, nearest_strike_distance(world, side));
      value -= outpost_early_penalty_ / (d * d);
    }
    if (!context.engaged) {
      value += outpost_calm_bonus_;
    }
    if (outpost_low_hp_ratio_ > 0.0 && hp_ratio < outpost_low_hp_ratio_) {
      value += outpost_low_hp_bonus_ *
               clamp01((outpost_low_hp_ratio_ - hp_ratio) / outpost_low_hp_ratio_);
    }
  }
  return value;
}

double UtilityTaskPolicy::score_scan(const WorldState& world, const Context& context,
                                     const TaskCall& /*call*/) const {
  const auto& up = world.upstream;
  const int max_hp = static_cast<int>(config_.number("self.max_hp").value_or(400.0));
  const double hp_need = clamp01(1.0 - static_cast<double>(up.self_hp) / std::max(1, max_hp));
  // 站到打击位附近（被击退 1 m 内）仍算“在打这个点”，否则 Scan 会在
  // 0.5 m 边界上从高分直接掉到 0.3，打不出“受攻击立刻切 Scan”。
  constexpr double kHoldRadius = 1.0;
  const bool at_own_highland =
      at_point(world, point_name(points2027::kOwnOutpostSide), kHoldRadius) ||
      at_point(world, point_name(points2027::kOwnOutpostOpposite), kHoldRadius);
  const bool at_enemy_highland =
      at_point(world, point_name(points2027::kEnemyOutpostSide), kHoldRadius);
  double value = 0.3;
  if (at_point(world, point_name(points2027::kOwnOutpostBuff), 0.5) && context.own_full &&
      context.own_alive) {
    value = 2.0 * context.own_hold + 0.8 * context.own_risk + 0.4 * hp_need + 0.5;
  } else if (at_point(world, point_name(points2027::kEnemyOutpostBuff), 0.5) &&
             context.enemy_full && context.enemy_alive) {
    value = 1.9 * context.enemy_hold + 0.4 * hp_need + 0.4 - 0.6 * context.own_risk;
  } else if (at_own_highland) {
    value = 2.0 * context.own_risk + 0.8 * context.own_attack + 0.35;
  } else if (at_enemy_highland) {
    value = 1.2 * context.enemy_attack + 1.6 * context.enemy_convert + 1.4 * context.enemy_hold +
            0.3 - 0.7 * context.own_risk;
  }
  // 已经站到高地增益区：驻留分数要盖过同区的其它 Navigate；交战时进一步提高，
  // 让 Outpost 立刻让位给 Scan。
  if (at_own_highland || at_enemy_highland) {
    // 敌方前哨可打、时间窗已开且当前没交战时，驻留加成让位给“去敌方高地开打”：
    // 否则站在己方高地的 Scan 会一直压过前往敌方高地的 Navigate，空站不打前哨。
    const int duration = static_cast<int>(config_.number("match.duration_s").value_or(420.0));
    const int elapsed = std::max(0, duration - up.game_time_remaining);
    const bool attack_window_open = static_cast<double>(elapsed) >= outpost_attack_after_s_;
    const bool enemy_outpost_targetable =
        !context.engaged && attack_window_open && context.enemy_attack > 0.5 &&
        outpost_owner(world, Side::kEnemy) == OutpostOwner::kEnemy &&
        outpost_hp(world, Side::kEnemy) > 0;
    if (!enemy_outpost_targetable) {
      value += gain_hold_bonus_;
    }
    if (context.engaged) {
      value += engaged_scan_bonus_;
    }
  }
  value -= strike_low_hp_penalty_ * self_safety_danger(world);
  return value;
}

void UtilityTaskPolicy::add_navigate_candidates(const WorldState& world, const Context& context,
                                                std::vector<Candidate>* out) const {
  // “安全时不回撤”只在敌方半场生效。己方半场安全低弹时，仍生成回基地
  // 补给 Navigate（已在基地附近则跳过，由基地驻留 Heal 负责）；危险时仍由
  // Heal 候选在基地与受控前哨增益点之间按 score_heal 比较。
  const bool need_heal = self_needs_heal(world);
  const bool low_ammo = static_cast<double>(world.upstream.self_ammo) < soft_low_ammo();
  const bool can_return_base = !need_heal && low_ammo && in_own_half(world);
  const std::string base(point_name(points2027::kOwnBaseSupply));
  const std::vector<std::string> points = {
      base,
      point_name(points2027::kOwnOutpostBuff),
      point_name(points2027::kEnemyOutpostBuff),
      point_name(points2027::kOwnOutpostSide),
      point_name(points2027::kOwnOutpostOpposite),
      point_name(points2027::kOwnOutpostFront),
      point_name(points2027::kEnemyOutpostSide),
      point_name(points2027::kEnemyOutpostFront),
  };
  for (const auto& point : points) {
    if (!valid_point(point)) {
      continue;
    }
    if (point == base && !can_return_base) {
      continue;
    }
    // 已在目标点附近时不再生成同点 Navigate，避免到达后反复成功/重启。
    if (distance_to(world, point) <= 0.2) {
      continue;
    }
    TaskCall call{"Navigate", NavigateParams{point, 0.2}, kNavigateTimeout};
    double score = score_navigate(world, context, point, call);
    if (score > -1.0e5) {
      out->push_back(Candidate{call, score, "navigate " + point});
    }
  }
}

void UtilityTaskPolicy::add_heal_candidates(const WorldState& world, const Context& context,
                                            std::vector<Candidate>* out) const {
  const int max_hp = static_cast<int>(config_.number("self.max_hp").value_or(400.0));
  const bool hp_not_full = world.upstream.self_hp < max_hp;
  // 回血只在低血阈值以下触发；300/400 这类轻伤不应打断占点/转场。
  // 或者血量安全度跌破 consider（受击密度高时即使血量还高也提前回血）。
  const bool need_heal = self_needs_heal(world);
  const bool low_ammo = static_cast<double>(world.upstream.self_ammo) < soft_low_ammo();
  const std::string base(point_name(points2027::kOwnBaseSupply));
  const bool free_pending = free_supply_ammo_pending(world);
  const bool at_base = at_point(world, base, 0.5);
  // 已经在基地补给点时，补完这一轮的免费批次/本地兑换/回血再走；
  // 这是驻留，不是从场上撤退。
  const bool base_damaged = at_base && hp_not_full;
  const bool can_buy_local = can_buy_local_ammo(world);
  const bool base_recovery =
      at_base && (free_pending || (low_ammo && can_buy_local) || base_damaged);
  // 安全（need_heal=false）时，敌方半场不会再因低弹或免费批次生成基地 Heal；
  // 己方半场的低弹回基地由 Navigate 候选负责。危险或已在基地时才生成基地 Heal。
  if (valid_point(base) && (need_heal || base_recovery)) {
    TaskCall call{"Heal", HealParams{base, true}, Duration{0}};
    double score = score_heal(world, context, base, call);
    // 已经在基地补给区时，Heal 不只是回血，也是“等待免费批次/本地兑换”
    // 的驻留任务。给它硬优先级，避免刚复活/补弹时又立刻离开。
    if (base_recovery) {
      score += kBaseRecoveryPriorityBonus;
    }
    out->push_back(Candidate{call, score, "heal " + base});
  }

  // 前哨站增益点参与回血的资格只由 need_heal 决定（低弹本身不触发）。
  // 是否回基地领免费弹、还是留在增益点回血并本地买弹，统一由 score_heal 打分。
  // 同一时刻只生成一个前哨增益点：区域内敌方前哨 buff 优先于己方前哨 buff；
  // 它与基地候选之间的取舍仍看总分。
  if (need_heal) {
    const bool in_center = inside_area(world, point_name(points2027::kHighlandAreaCenter));
    const std::string enemy(point_name(points2027::kEnemyOutpostBuff));
    const bool enemy_area =
        in_center || inside_area(world, point_name(points2027::kHighlandAreaEnemy));
    if (valid_point(enemy) && context.enemy_full && context.enemy_alive && enemy_area) {
      TaskCall call{"Heal", HealParams{enemy, false}, Duration{0}};
      out->push_back(Candidate{
          call, score_heal(world, context, enemy, call) + kAreaHealPriorityBonus, "heal " + enemy});
    } else {
      const std::string own(point_name(points2027::kOwnOutpostBuff));
      const bool own_area =
          in_center || inside_area(world, point_name(points2027::kHighlandAreaOur));
      if (valid_point(own) && context.own_full && context.own_alive && own_area) {
        TaskCall call{"Heal", HealParams{own, false}, Duration{0}};
        out->push_back(Candidate{
            call, score_heal(world, context, own, call) + kAreaHealPriorityBonus, "heal " + own});
      }
    }
  }
}

void UtilityTaskPolicy::add_outpost_candidates(const WorldState& world, const Context& context,
                                               std::vector<Candidate>* out) const {
  for (Side side : {Side::kOwn, Side::kEnemy}) {
    // 被攻击时立刻让位给 Scan：不要站桩拆前哨。
    if (context.engaged) {
      continue;
    }
    const int hp = outpost_hp(world, side);
    const auto owner = outpost_owner(world, side);
    if (owner != OutpostOwner::kEnemy || hp <= 0 || !near_any_strike(world, side)) {
      continue;
    }
    TaskCall call{"Outpost", OutpostParams{side}, Duration{0}};
    const double score = score_outpost(world, context, side, call);
    if (score > -1.0e5) {
      out->push_back(Candidate{call, score, side == Side::kOwn ? "outpost own" : "outpost enemy"});
    }
  }
}

void UtilityTaskPolicy::add_scan_candidate(const WorldState& world, const Context& context,
                                           std::vector<Candidate>* out) const {
  TaskCall call{"Scan", ScanParams{}, Duration{0}};
  out->push_back(Candidate{call, score_scan(world, context, call), "scan"});
}

std::vector<UtilityTaskPolicy::Candidate> UtilityTaskPolicy::candidates(
    const WorldState& world, const Context& context) const {
  std::vector<Candidate> out;
  add_heal_candidates(world, context, &out);
  add_navigate_candidates(world, context, &out);
  add_outpost_candidates(world, context, &out);
  add_scan_candidate(world, context, &out);
  return out;
}

TaskPlan UtilityTaskPolicy::decide(const WorldState& world,
                                   const std::optional<TaskSnapshot>& active_task,
                                   const HistoryView& history) const {
  TaskPlan plan;
  if (!world.upstream.valid || !world.self.valid ||
      world.upstream.game_status != GameStatus::kRunning) {
    return plan;
  }
  if (world.upstream.self_hp <= 0) {
    plan.call = TaskCall{"Respawn", RespawnParams{}, Duration{0}};
    plan.rationale = "dead -> respawn";
    return plan;
  }

  const Context context = make_context(world);
  std::vector<Candidate> list = candidates(world, context);
  const int max_hp = static_cast<int>(config_.number("self.max_hp").value_or(400.0));
  const bool critical_hp =
      world.upstream.self_hp > 0 && (world.upstream.self_hp < max_hp * critical_hp_ratio_ ||
                                     self_safety(world) < safety_critical_);
  const bool healing = active_task.has_value() && active_task->status == TaskStatus::kRunning &&
                       active_task->task == "Heal" && world.upstream.self_hp < max_hp;
  if (healing && active_task->call.has_value()) {
    const auto* heal = std::get_if<HealParams>(&active_task->call->params);
    // 已经开始的 Heal 继续到满血；低弹本身不再把它强制切回基地，
    // 是否改去基地由 need_heal 和基地/增益点打分决定。
    if (heal != nullptr) {
      bool already_listed = false;
      for (const auto& candidate : list) {
        if (candidate.call == *active_task->call) {
          already_listed = true;
          break;
        }
      }
      if (!already_listed) {
        list.push_back(Candidate{*active_task->call,
                                 score_heal(world, context, heal->heal_point, *active_task->call),
                                 "continue heal " + heal->heal_point});
      }
    }
  }
  if (critical_hp || healing) {
    // 低血 / 正在回血时只允许恢复类任务，避免 Heal 被“回防/占点”抢断并在任务间抖动。
    std::vector<Candidate> heals;
    for (const auto& candidate : list) {
      if (candidate.call.task == "Heal") {
        heals.push_back(candidate);
      }
    }
    if (!heals.empty()) {
      list = std::move(heals);
    }
  }
  for (auto& candidate : list) {
    if (active_task.has_value() && active_task->status == TaskStatus::kRunning &&
        active_task->call.has_value() && *active_task->call == candidate.call) {
      candidate.score += continue_bonus_;
    } else if (active_task.has_value() && active_task->status == TaskStatus::kRunning) {
      candidate.score -= switch_penalty_;
    }
    if (history.previous_task.has_value() && history.previous_task->call.has_value() &&
        *history.previous_task->call == candidate.call) {
      candidate.score += last_call_bonus_;
    }
  }

  std::sort(list.begin(), list.end(),
            [](const Candidate& a, const Candidate& b) { return a.score > b.score; });
  if (list.empty()) {
    return plan;
  }

  plan.call = list.front().call;
  std::ostringstream rationale;
  rationale << list.front().reason << " score=" << list.front().score;
  const std::size_t top = std::min<std::size_t>(3, list.size());
  for (std::size_t i = 1; i < top; ++i) {
    rationale << "; " << list[i].reason << "=" << list[i].score;
  }
  plan.rationale = rationale.str();
  return plan;
}

}  // namespace sentry_decision
