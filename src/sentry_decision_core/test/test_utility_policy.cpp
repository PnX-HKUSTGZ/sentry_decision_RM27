#include <cstdio>
#include <string>

#include "sentry_decision_core/utility_task_policy.hpp"

using namespace sentry_decision;

namespace {

int g_failures = 0;

void check(bool ok, const char* expr, const char* file, int line) {
  if (!ok) {
    std::printf("CHECK failed: %s (%s:%d)\n", expr, file, line);
    ++g_failures;
  }
}

#define CHECK(cond) check((cond), #cond, __FILE__, __LINE__)

PolicyConfig make_config() {
  PolicyConfig config;
  config.numbers["self.max_hp"] = 400.0;
  config.numbers["nav.low_ammo"] = 50.0;
  config.numbers["match.duration_s"] = 420.0;
  config.points["own_base_supply"] = Point2D{0.0, 0.0, 0.0};
  config.point_radius["own_base_supply"] = 0.5;
  config.points["own_outpost_buff"] = Point2D{2.0, 0.0, 0.0};
  config.point_radius["own_outpost_buff"] = 0.5;
  config.points["enemy_outpost_buff"] = Point2D{-2.0, 0.0, 0.0};
  config.point_radius["enemy_outpost_buff"] = 0.5;
  config.points["own_outpost_side"] = Point2D{2.0, 2.0, 0.0};
  config.point_radius["own_outpost_side"] = 0.5;
  config.points["own_outpost_opposite"] = Point2D{2.0, -2.0, 0.0};
  config.point_radius["own_outpost_opposite"] = 0.5;
  config.points["own_outpost_front"] = Point2D{1.0, 0.0, 0.0};
  config.points["enemy_outpost_side"] = Point2D{-2.0, 2.0, 0.0};
  config.point_radius["enemy_outpost_side"] = 0.5;
  config.points["enemy_outpost_front"] = Point2D{-1.0, 0.0, 0.0};
  config.points["highland_area_center"] = Point2D{2.0, 2.0, 0.0};
  config.point_radius["highland_area_center"] = 0.5;
  config.points["highland_area_our"] = Point2D{2.0, 3.0, 0.0};
  config.point_radius["highland_area_our"] = 0.5;
  config.points["highland_area_enemy"] = Point2D{-2.0, 2.0, 0.0};
  config.point_radius["highland_area_enemy"] = 0.5;
  return config;
}

// 生产 profile 的进攻性参数；用于覆盖「临时控制」等新增行为。
PolicyConfig make_aggressive_config() {
  PolicyConfig config = make_config();
  config.numbers["utility.outpost_attack_after_s"] = 180.0;
  config.numbers["utility.outpost_early_penalty"] = 4.0;
  config.numbers["utility.outpost_calm_bonus"] = 1.0;
  config.numbers["utility.outpost_low_hp_bonus"] = 2.0;
  config.numbers["utility.outpost_low_hp_ratio"] = 0.35;
  config.numbers["utility.advantage_prior"] = 0.25;
  config.numbers["utility.advantage_base_weight"] = 0.35;
  config.numbers["utility.advantage_outpost_weight"] = 0.35;
  config.numbers["utility.advantage_control_weight"] = 0.15;
  return config;
}

WorldState make_world(double x = 0.0, double y = 0.0) {
  WorldState world;
  world.self.valid = true;
  world.self.pose = Point2D{x, y, 0.0};
  world.upstream.valid = true;
  world.upstream.game_status = GameStatus::kRunning;
  world.upstream.game_time_remaining = 240;
  world.upstream.self_hp = 400;
  world.upstream.self_ammo = 200;
  world.upstream.coins = 500;
  world.upstream.our_outpost_hp = 1000;
  world.upstream.our_outpost_control = OutpostControl::kOwnFull;
  world.upstream.our_outpost_owner = OutpostOwner::kOwn;
  world.upstream.enemy_outpost_hp = 1000;
  world.upstream.enemy_outpost_control = OutpostControl::kNotOwned;
  world.upstream.enemy_outpost_owner = OutpostOwner::kEnemy;
  return world;
}

std::string target_of(const TaskPlan& plan) {
  if (!plan.call.has_value()) {
    return {};
  }
  if (const auto* nav = std::get_if<NavigateParams>(&plan.call->params)) {
    return nav->target;
  }
  if (const auto* heal = std::get_if<HealParams>(&plan.call->params)) {
    return heal->heal_point;
  }
  return {};
}

// 己方前哨已经回到完全控制、人在己方高地：敌方前哨可打且时间窗已开时，
// 应该离开己方高地去进攻，而不是靠 Scan 的驻留加成一直占着。
void test_leave_own_highland_for_enemy_outpost() {
  const PolicyConfig config = make_aggressive_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, -2.0);  // 己方高地 opposite
  world.upstream.game_time_remaining = 205;  // elapsed 215 > 180 窗口

  TaskSnapshot active;
  active.task = "Scan";
  active.status = TaskStatus::kRunning;
  active.call = TaskCall{"Scan", ScanParams{}, Duration{0}};

  const TaskPlan plan = policy.decide(world, active, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Scan");
  if (plan.call->task == "Navigate") {
    CHECK(target_of(plan) == "enemy_outpost_side" || target_of(plan) == "enemy_outpost_front" ||
          target_of(plan) == "enemy_outpost_buff");
  }
}

void test_dead_respawns() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world();
  world.upstream.self_hp = 0;
  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Respawn");
}

void test_own_risk_does_not_overextend() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 2.0);
  world.upstream.our_outpost_control = OutpostControl::kOwnTemporary;
  world.our_outpost_trend.under_attack = true;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Outpost");
  if (plan.call->task == "Navigate") {
    const std::string target = target_of(plan);
    CHECK(target.rfind("own_", 0) == 0);
  }
}

void test_own_risk_overrides_enemy_attack_from_far() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方高地
  world.upstream.our_outpost_control = OutpostControl::kOwnTemporary;
  world.our_outpost_trend.under_attack = true;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Outpost");
  if (plan.call->task == "Navigate") {
    CHECK(target_of(plan).rfind("own_", 0) == 0);
  }
}

void test_temp_own_control_counts_as_defense() {
  const PolicyConfig config = make_aggressive_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方高地
  world.upstream.our_outpost_hp = 200;
  world.upstream.our_outpost_control = OutpostControl::kOwnTemporary;
  world.our_outpost_trend.under_attack = false;  // 只靠临时控制，不依赖 1.5 s 受击窗口
  world.upstream.enemy_outpost_control = OutpostControl::kOwnTemporary;

  TaskSnapshot active;
  active.task = "Outpost";
  active.status = TaskStatus::kRunning;
  active.call = TaskCall{"Outpost", OutpostParams{Side::kEnemy}, Duration{0}};

  const TaskPlan plan = policy.decide(world, active, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Outpost");
  if (plan.call->task == "Navigate") {
    CHECK(target_of(plan).rfind("own_", 0) == 0);
  }
}

void test_own_highland_does_not_hop_to_other_highland() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 2.0);  // 己方 side
  world.upstream.our_outpost_control = OutpostControl::kOwnTemporary;
  world.our_outpost_trend.under_attack = true;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(!(plan.call->task == "Navigate" && target_of(plan).rfind("own_outpost_", 0) == 0));
}

void test_engaged_switches_outpost_to_scan() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方 side 打击点
  world.upstream.game_time_remaining = 420;

  TaskSnapshot active;
  active.task = "Outpost";
  active.status = TaskStatus::kRunning;
  active.call = TaskCall{"Outpost", OutpostParams{Side::kEnemy}, Duration{0}};

  TaskPlan plan = policy.decide(world, active, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Outpost");

  // 受攻击后应立刻从拆前哨切到 Scan。
  world.engagement.engaged = true;
  plan = policy.decide(world, active, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Scan");
}

void test_low_ammo_retreat_survives_damage() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方 side，正在低弹回撤
  world.upstream.game_time_remaining = 420;
  world.upstream.self_ammo = 48;  // < nav.low_ammo
  world.upstream.self_hp = 230;   // < 60%，但还没到 Heal 的 100

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Navigate");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_targetable_outpost_beats_idle_scan() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方 side，没交战
  world.upstream.game_time_remaining = 420;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Outpost");
}

void test_invalid_own_buff_moves_to_highland() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 0.0);  // 己方 buff
  world.upstream.our_outpost_control = OutpostControl::kOwnTemporary;
  world.our_outpost_trend.under_attack = true;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Navigate");
  const std::string target = target_of(plan);
  CHECK(target == "own_outpost_side" || target == "own_outpost_opposite");
}

void test_active_heal_is_not_preempted_before_full() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, -2.0);
  world.upstream.self_hp = 280;
  world.upstream.our_outpost_control = OutpostControl::kOwnTemporary;
  world.our_outpost_trend.under_attack = true;

  TaskSnapshot heal;
  heal.task = "Heal";
  heal.call = TaskCall{"Heal", HealParams{"own_base_supply", true}, Duration{0}};
  heal.status = TaskStatus::kRunning;

  const TaskPlan plan = policy.decide(world, heal, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_area_priority_overrides_active_base_heal() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 2.0);  // highland_area_center / our
  world.upstream.self_hp = 100;
  world.upstream.self_ammo = 200;

  TaskSnapshot heal;
  heal.task = "Heal";
  heal.call = TaskCall{"Heal", HealParams{"own_base_supply", true}, Duration{0}};
  heal.status = TaskStatus::kRunning;

  const TaskPlan plan = policy.decide(world, heal, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_outpost_buff");
}

void test_enemy_area_has_priority_over_own_outpost_even_with_low_ammo() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 仅 highland_area_enemy
  world.upstream.self_hp = 100;
  world.upstream.self_ammo = 40;
  world.upstream.enemy_outpost_hp = 500;
  world.upstream.enemy_outpost_control = OutpostControl::kOwnFull;
  world.upstream.enemy_outpost_owner = OutpostOwner::kOwn;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "enemy_outpost_buff");
}

void test_outside_highland_area_heals_at_base() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 0.0);  // 己方 buff，但不在 highland_area 内
  world.upstream.self_hp = 100;
  world.upstream.self_ammo = 200;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_low_ammo_returns_to_base() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, -2.0);  // 敌方 opposite
  world.upstream.self_ammo = 10;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Navigate");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_low_hp_after_respawn_heals_at_base() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, -2.0);
  world.upstream.self_hp = 40;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_low_hp_on_own_highland_heals_at_own_outpost_buff() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 2.0);  // 己方 side 高地
  world.upstream.self_hp = 100;
  world.upstream.self_ammo = 200;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_outpost_buff");
}

void test_own_area_without_center_heals_at_own_outpost_buff() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 3.0);  // 仅 highland_area_our
  world.upstream.self_hp = 100;
  world.upstream.self_ammo = 200;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_outpost_buff");
}

void test_light_damage_in_own_area_does_not_start_heal() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 2.0);  // highland_area_center / our
  world.upstream.self_hp = 300;
  world.upstream.self_ammo = 200;
  world.upstream.game_time_remaining = 420;  // 无待领免费发弹
  world.supply_claimed_minutes = 0;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Heal");
}

void test_low_hp_with_low_ammo_uses_available_own_buff() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 2.0);
  world.upstream.self_hp = 100;
  world.upstream.self_ammo = 40;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  // 低弹不再阻止先用仍归我方控制的前哨增益点回血。
  CHECK(target_of(plan) == "own_outpost_buff");
}

void test_destroyed_own_buff_low_hp_heals_at_base() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 0.0);  // 己方 buff
  world.upstream.self_hp = 40;
  world.upstream.our_outpost_control = OutpostControl::kOwnTemporary;
  world.upstream.our_outpost_hp = 0;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_full_own_outpost_under_attack_stays_buff() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 0.0);  // 己方 buff
  world.our_outpost_trend.under_attack = true;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Scan" || plan.call->task == "Heal");
  if (plan.call->task == "Heal") {
    CHECK(target_of(plan) == "own_outpost_buff");
  }
}

void test_both_full_defends_enemy_half() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 0.0);
  world.upstream.enemy_outpost_control = OutpostControl::kOwnFull;
  world.upstream.enemy_outpost_owner = OutpostOwner::kOwn;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Scan" || plan.call->task == "Navigate");
  if (plan.call->task == "Navigate") {
    CHECK(target_of(plan).rfind("enemy_", 0) == 0);
  }
}

void test_enemy_outpost_attack_from_highland() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Outpost");
  CHECK(std::get<OutpostParams>(plan.call->params).target_side == Side::kEnemy);
}

void test_front_prefers_highland_when_capture_needed() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-1.0, 0.0);
  world.upstream.enemy_outpost_hp = 1000;
  world.upstream.enemy_outpost_control = OutpostControl::kNotOwned;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Navigate");
  const std::string target = target_of(plan);
  CHECK(target == "enemy_outpost_side");
}

void test_front_finishes_low_hp_outpost() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-1.0, 0.0);
  world.upstream.enemy_outpost_hp = 100;
  world.upstream.enemy_outpost_control = OutpostControl::kNotOwned;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Outpost");
}

void test_destroyed_enemy_outpost_is_contested() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-1.0, 0.0);  // 敌方 front
  world.upstream.enemy_outpost_hp = 0;
  world.upstream.enemy_outpost_control = OutpostControl::kNotOwned;
  world.upstream.enemy_outpost_owner = OutpostOwner::kEnemy;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Navigate");
  const std::string target = target_of(plan);
  CHECK(target == "enemy_outpost_side");
}

void test_low_ammo_overrides_enemy_outpost_attack() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方高地
  world.upstream.enemy_outpost_control = OutpostControl::kOwnTemporary;
  world.upstream.self_ammo = 0;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Navigate");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_damaged_at_base_heals_after_ammo() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(0.0, 0.0);
  world.upstream.self_hp = 200;
  world.upstream.self_ammo = 200;
  world.upstream.coins = 500;
  world.upstream.game_time_remaining = 420;  // 无免费批次

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_low_ammo_at_base_stays_for_local_exchange() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(0.0, 0.0);
  world.upstream.self_ammo = 10;
  world.upstream.coins = 500;
  world.upstream.game_time_remaining = 420;  // 无免费批次，本地兑换
  world.supply_claimed_minutes = 0;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_free_batch_at_base_stays_for_supply() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(0.0, 0.0);
  world.upstream.self_ammo = 200;
  world.upstream.coins = 500;
  world.upstream.game_time_remaining = 330;  // elapsed 90 s -> 免费批次
  world.supply_claimed_minutes = 0;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

void test_full_hp_at_base_without_ammo_need_does_not_select_heal() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(0.0, 0.0);
  world.upstream.self_ammo = 200;
  world.upstream.coins = 500;
  world.upstream.game_time_remaining = 420;  // 无免费批次
  world.supply_claimed_minutes = 0;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Heal");
}

void test_no_navigate_churn_at_destination() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 0.0);  // 己方前哨站 buff

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(!(plan.call->task == "Navigate" && target_of(plan) == "own_outpost_buff"));
}

void test_owned_outpost_is_not_attacked() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-1.0, 0.0);
  world.upstream.enemy_outpost_control = OutpostControl::kOwnTemporary;
  world.upstream.enemy_outpost_owner = OutpostOwner::kOwn;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Outpost");
}

void test_enemy_outpost_early_penalty_suppresses_outpost() {
  PolicyConfig config = make_config();
  config.numbers["utility.outpost_attack_after_s"] = 180.0;
  config.numbers["utility.outpost_early_penalty"] = 4.0;
  config.numbers["utility.outpost_calm_bonus"] = 1.0;
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方 side 高地上
  world.upstream.game_time_remaining = 300;  // elapsed 120 s

  TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Outpost");

  world.upstream.game_time_remaining = 200;  // elapsed 220 s
  plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Outpost");
}

void test_advantage_bias_prefers_enemy_side() {
  PolicyConfig config = make_config();
  config.numbers["utility.advantage_prior"] = 0.5;
  config.numbers["utility.point_weight.enemy_outpost_side"] = 1.2;
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(0.0, 0.0);
  world.upstream.game_time_remaining = 420;  // 避免免费补给批次干扰

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Navigate");
  CHECK(target_of(plan) == "enemy_outpost_side");
}


PolicyConfig make_soft_ammo_config() {
  PolicyConfig config = make_config();
  config.numbers["nav.low_ammo"] = 5.0;
  config.numbers["nav.ammo_soft_low"] = 50.0;
  config.numbers["utility.supply_ammo_weight"] = 12.0;
  config.numbers["utility.supply_batch_weight"] = 1.5;
  return config;
}

// 软阈值 50 之上不应因为弹药回城（满弹/半弹都在外打）。
void test_ammo_above_soft_threshold_does_not_return_home() {
  const PolicyConfig config = make_soft_ammo_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方高地
  world.upstream.game_time_remaining = 420;
  world.upstream.self_ammo = 80;
  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(target_of(plan) != "own_base_supply");
}

// 20 发（低于软阈值 50、无免费批次）时回城；45 发时仍继续打。
void test_soft_threshold_scales_with_remaining_ammo() {
  const PolicyConfig config = make_soft_ammo_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);
  world.upstream.game_time_remaining = 420;
  world.upstream.self_ammo = 45;
  TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  const std::string at_45 = target_of(plan);
  world.upstream.self_ammo = 20;
  plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(target_of(plan) == "own_base_supply");
  CHECK(at_45 != "own_base_supply");
}

// 未领取的免费批次越多，同样的剩余弹药越愿意回城。
void test_unclaimed_free_batches_push_resupply_higher() {
  const PolicyConfig config = make_soft_ammo_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);
  world.upstream.self_ammo = 30;
  world.supply_claimed_minutes = 0;
  world.upstream.game_time_remaining = 420;  // 0 批
  TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  const std::string no_batch = target_of(plan);
  world.upstream.game_time_remaining = 120;  // elapsed 300 -> 5 批，封顶 4 批
  plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(target_of(plan) == "own_base_supply");
  CHECK(no_batch != "own_base_supply");
}

// 低于硬阈值 5 发时回城压过抢点，哪怕只剩 4 发也优先补给。
void test_hard_low_ammo_still_forces_return() {
  const PolicyConfig config = make_soft_ammo_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);
  world.upstream.enemy_outpost_control = OutpostControl::kOwnTemporary;
  world.upstream.self_ammo = 4;
  world.upstream.game_time_remaining = 420;
  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(target_of(plan) == "own_base_supply");
}
// 血量 180：高于 retreat_hp(100) 但低于 critical 比例 0.5；以前不会生成 Heal，
// 现在由 HpSafety 触发回血候选并由临界过滤强制回血。
void test_hp_between_retreat_and_critical_now_heals() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, -2.0);
  world.upstream.game_time_remaining = 420;
  world.upstream.self_hp = 180;
  world.upstream.self_ammo = 200;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

// 安全度跌破 safety_consider 会生成回血候选；在己方高地时优先吃己方前哨 buff。
void test_low_safety_generates_area_heal_above_hp_threshold() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(2.0, 2.0);
  world.upstream.game_time_remaining = 420;
  world.upstream.self_hp = 300;
  world.upstream.self_ammo = 200;

  TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Heal");

  world.hp_safety.valid = true;
  world.hp_safety.value = 0.45;
  world.hp_safety.macro = 0.6;
  world.hp_safety.micro = 0.15;
  plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_outpost_buff");
}

// 集中受击把安全度压到 safety_critical 以下时，即使血量还高于 critical_hp 也强制回血。
void test_focus_fire_critical_forces_heal_above_hp_gate() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, -2.0);
  world.upstream.game_time_remaining = 420;
  world.upstream.self_hp = 250;
  world.upstream.self_ammo = 200;

  TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task != "Heal");

  world.hp_safety.valid = true;
  world.hp_safety.value = 0.25;
  world.hp_safety.macro = 0.6;
  world.hp_safety.micro = 0.35;
  plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}

// 阵亡在仍归我方完全控制的敌方前哨站增益点：复活后应直接在该增益点回血。
void test_respawn_uses_controlled_enemy_buff_when_available() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);  // 敌方高地增益点附近
  world.upstream.self_hp = 40;
  world.upstream.self_ammo = 242;
  world.upstream.enemy_outpost_hp = 500;
  world.upstream.enemy_outpost_control = OutpostControl::kOwnFull;
  world.upstream.enemy_outpost_owner = OutpostOwner::kOwn;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "enemy_outpost_buff");
}

// 复活时若前哨控制权已在读条期间丢失，增益点不可用，只能回基地。
void test_respawn_falls_back_to_base_when_buff_lost() {
  const PolicyConfig config = make_config();
  UtilityTaskPolicy policy(config);
  WorldState world = make_world(-2.0, 2.0);
  world.upstream.self_hp = 40;
  world.upstream.self_ammo = 242;
  world.upstream.enemy_outpost_hp = 500;
  world.upstream.enemy_outpost_control = OutpostControl::kNotOwned;
  world.upstream.enemy_outpost_owner = OutpostOwner::kEnemy;

  const TaskPlan plan = policy.decide(world, std::nullopt, HistoryView{});
  CHECK(plan.call.has_value());
  CHECK(plan.call->task == "Heal");
  CHECK(target_of(plan) == "own_base_supply");
}
}  // namespace

int main() {
  test_dead_respawns();
  test_own_risk_does_not_overextend();
  test_own_risk_overrides_enemy_attack_from_far();
  test_temp_own_control_counts_as_defense();
  test_own_highland_does_not_hop_to_other_highland();
  test_invalid_own_buff_moves_to_highland();
  test_active_heal_is_not_preempted_before_full();
  test_low_ammo_returns_to_base();
  test_low_ammo_overrides_enemy_outpost_attack();
  test_low_hp_after_respawn_heals_at_base();
  test_low_hp_on_own_highland_heals_at_own_outpost_buff();
  test_own_area_without_center_heals_at_own_outpost_buff();
  test_light_damage_in_own_area_does_not_start_heal();
  test_low_hp_with_low_ammo_uses_available_own_buff();
  test_area_priority_overrides_active_base_heal();
  test_enemy_area_has_priority_over_own_outpost_even_with_low_ammo();
  test_outside_highland_area_heals_at_base();
  test_destroyed_own_buff_low_hp_heals_at_base();
  test_full_own_outpost_under_attack_stays_buff();
  test_both_full_defends_enemy_half();
  test_enemy_outpost_attack_from_highland();
  test_front_prefers_highland_when_capture_needed();
  test_front_finishes_low_hp_outpost();
  test_engaged_switches_outpost_to_scan();
  test_low_ammo_retreat_survives_damage();
  test_targetable_outpost_beats_idle_scan();
  test_destroyed_enemy_outpost_is_contested();
  test_damaged_at_base_heals_after_ammo();
  test_low_ammo_at_base_stays_for_local_exchange();
  test_free_batch_at_base_stays_for_supply();
  test_full_hp_at_base_without_ammo_need_does_not_select_heal();
  test_no_navigate_churn_at_destination();
  test_owned_outpost_is_not_attacked();
  test_enemy_outpost_early_penalty_suppresses_outpost();
  test_advantage_bias_prefers_enemy_side();
  test_leave_own_highland_for_enemy_outpost();
  test_ammo_above_soft_threshold_does_not_return_home();
  test_soft_threshold_scales_with_remaining_ammo();
  test_unclaimed_free_batches_push_resupply_higher();
  test_hard_low_ammo_still_forces_return();

  test_hp_between_retreat_and_critical_now_heals();
  test_low_safety_generates_area_heal_above_hp_threshold();
  test_focus_fire_critical_forces_heal_above_hp_gate();
  test_respawn_uses_controlled_enemy_buff_when_available();
  test_respawn_falls_back_to_base_when_buff_lost();
  if (g_failures == 0) {
    std::printf("all utility policy tests passed\n");
    return 0;
  }
  std::printf("%d checks failed\n", g_failures);
  return 1;
}
