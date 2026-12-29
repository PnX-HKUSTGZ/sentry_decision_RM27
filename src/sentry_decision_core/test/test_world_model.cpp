#include <cmath>
#include <cstdio>

#include "sentry_decision_core/world_model.hpp"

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

class FakeUpstream : public UpstreamSource {
 public:
  UpstreamState state;
  bool available = true;
  bool upstream(UpstreamState* out) const override {
    if (!available) {
      return false;
    }
    *out = state;
    return true;
  }
};

class FakeOdometry : public OdometrySource {
 public:
  SelfState state;
  bool available = true;
  bool odometry(SelfState* out) const override {
    if (!available) {
      return false;
    }
    *out = state;
    return true;
  }
};

class FakeNavigation : public NavigationSink {
 public:
  NavState state;
  Point2D last_goal{};
  bool goal_sent = false;
  bool canceled = false;
  void send_goal(const Point2D& goal) override {
    last_goal = goal;
    goal_sent = true;
  }
  void cancel_goal() override {
    canceled = true;
  }
  NavState status() const override {
    return state;
  }
};

void test_fresh_inputs() {
  const TimePoint t0{};
  FakeUpstream upstream;
  upstream.state.stamp = t0;
  upstream.state.valid = true;
  upstream.state.self_hp = 400;
  FakeOdometry odometry;
  odometry.state.stamp = t0;
  odometry.state.valid = true;
  FakeNavigation navigation;
  navigation.state.stamp = t0;
  navigation.state.valid = true;

  WorldModel model(upstream, odometry, navigation,
                   WorldTimeouts{Duration{100}, Duration{50}, Duration{100}});
  const WorldState state = model.snapshot(t0);
  CHECK(state.upstream.valid);
  CHECK(state.upstream.self_hp == 400);
  CHECK(state.self.valid);
  CHECK(state.nav.valid);
}

void test_timeout_marks_invalid() {
  const TimePoint t0{};
  FakeUpstream upstream;
  upstream.state.stamp = t0;
  upstream.state.valid = true;
  FakeOdometry odometry;
  odometry.state.stamp = t0;
  odometry.state.valid = true;
  FakeNavigation navigation;
  navigation.state.stamp = t0;
  navigation.state.valid = true;

  WorldTimeouts timeouts;
  timeouts.upstream = Duration{100};
  timeouts.odometry = Duration{50};
  timeouts.navigation = Duration{100};
  WorldModel model(upstream, odometry, navigation, timeouts);

  const WorldState fresh_state = model.snapshot(t0);
  CHECK(fresh_state.upstream.valid);
  CHECK(fresh_state.self.valid);
  CHECK(fresh_state.nav.valid);

  const WorldState stale_state = model.snapshot(t0 + Duration{101});
  CHECK(!stale_state.upstream.valid);
  CHECK(!stale_state.self.valid);
  CHECK(!stale_state.nav.valid);
}

void test_unavailable_source() {
  const TimePoint t0{};
  FakeUpstream upstream;
  upstream.available = false;
  FakeOdometry odometry;
  odometry.available = false;
  FakeNavigation navigation;

  WorldModel model(upstream, odometry, navigation,
                   WorldTimeouts{Duration{100}, Duration{50}, Duration{100}});
  const WorldState state = model.snapshot(t0);
  CHECK(!state.upstream.valid);
  CHECK(!state.self.valid);
  CHECK(!state.nav.valid);
}

WorldModel make_owner_model(FakeUpstream* upstream, FakeOdometry* odometry,
                            FakeNavigation* navigation) {
  const TimePoint t0{};
  upstream->state.stamp = t0;
  upstream->state.valid = true;
  upstream->state.game_status = GameStatus::kRunning;
  upstream->state.our_outpost_hp = 1000;
  upstream->state.our_outpost_control = OutpostControl::kOwnFull;
  upstream->state.enemy_outpost_hp = 1000;
  upstream->state.enemy_outpost_control = OutpostControl::kNotOwned;
  odometry->state.stamp = t0;
  odometry->state.valid = true;
  navigation->state.stamp = t0;
  navigation->state.valid = true;
  return WorldModel(*upstream, *odometry, *navigation,
                    WorldTimeouts{Duration{10000}, Duration{10000}, Duration{10000}});
}

void test_outpost_owner_rebuild_toggles() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_owner_model(&upstream, &odometry, &navigation);

  const WorldState initial = model.snapshot(t0);
  CHECK(initial.upstream.our_outpost_owner == OutpostOwner::kOwn);
  CHECK(initial.upstream.enemy_outpost_owner == OutpostOwner::kEnemy);

  // 己方完全控制被击毁 -> 己方临时控制，HP 0；归属不变。
  upstream.state.stamp = t0 + Duration{100};
  upstream.state.our_outpost_hp = 0;
  upstream.state.our_outpost_control = OutpostControl::kOwnTemporary;
  const WorldState broken = model.snapshot(t0 + Duration{100});
  CHECK(broken.upstream.our_outpost_owner == OutpostOwner::kOwn);

  // HP 上升 = 重建；控制方为敌方，归属反转到敌方。
  upstream.state.stamp = t0 + Duration{200};
  upstream.state.our_outpost_hp = 500;
  upstream.state.our_outpost_control = OutpostControl::kNotOwned;
  const WorldState rebuilt = model.snapshot(t0 + Duration{200});
  CHECK(rebuilt.upstream.our_outpost_owner == OutpostOwner::kEnemy);

  const WorldState settled = model.snapshot(t0 + Duration{1300});
  CHECK(settled.upstream.our_outpost_owner == OutpostOwner::kEnemy);
}

void test_outpost_owner_temporary_lag_keeps_toggle() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_owner_model(&upstream, &odometry, &navigation);

  upstream.state.stamp = t0 + Duration{100};
  upstream.state.enemy_outpost_hp = 0;
  upstream.state.enemy_outpost_control = OutpostControl::kOwnTemporary;
  const WorldState broken = model.snapshot(t0 + Duration{100});
  CHECK(broken.upstream.enemy_outpost_owner == OutpostOwner::kEnemy);

  // 路径 1 击毁：HP 0 -> 500；控制位暂时仍是「我方临时」，不能据此改成己方。
  upstream.state.stamp = t0 + Duration{200};
  upstream.state.enemy_outpost_hp = 500;
  const WorldState rebuilt = model.snapshot(t0 + Duration{200});
  CHECK(rebuilt.upstream.enemy_outpost_owner == OutpostOwner::kOwn);

  const WorldState settled = model.snapshot(t0 + Duration{1300});
  CHECK(settled.upstream.enemy_outpost_owner == OutpostOwner::kOwn);
}

void test_outpost_owner_full_control_corrects() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_owner_model(&upstream, &odometry, &navigation);

  upstream.state.stamp = t0 + Duration{100};
  upstream.state.enemy_outpost_control = OutpostControl::kOwnFull;
  const WorldState state = model.snapshot(t0 + Duration{100});
  CHECK(state.upstream.enemy_outpost_owner == OutpostOwner::kOwn);
}

void test_outpost_owner_resets_outside_match() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_owner_model(&upstream, &odometry, &navigation);

  upstream.state.stamp = t0 + Duration{100};
  upstream.state.our_outpost_hp = 0;
  upstream.state.our_outpost_control = OutpostControl::kOwnTemporary;
  const WorldState broken = model.snapshot(t0 + Duration{100});
  CHECK(broken.upstream.our_outpost_owner == OutpostOwner::kOwn);

  upstream.state.stamp = t0 + Duration{200};
  upstream.state.our_outpost_hp = 500;
  upstream.state.our_outpost_control = OutpostControl::kNotOwned;
  const WorldState changed = model.snapshot(t0 + Duration{200});
  CHECK(changed.upstream.our_outpost_owner == OutpostOwner::kEnemy);

  upstream.state.stamp = t0 + Duration{300};
  upstream.state.game_status = GameStatus::kPreparation;
  const WorldState reset = model.snapshot(t0 + Duration{300});
  CHECK(reset.upstream.our_outpost_owner == OutpostOwner::kOwn);
  CHECK(reset.upstream.enemy_outpost_owner == OutpostOwner::kEnemy);
}

void test_outpost_hp_trend_and_attack_flag() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_owner_model(&upstream, &odometry, &navigation);

  const WorldState initial = model.snapshot(t0);
  CHECK(initial.our_outpost_trend.hp_delta_1s == 0);
  CHECK(!initial.our_outpost_trend.under_attack);

  upstream.state.stamp = t0 + Duration{100};
  upstream.state.our_outpost_hp = 700;
  const WorldState hit = model.snapshot(t0 + Duration{100});
  CHECK(hit.our_outpost_trend.under_attack);

  upstream.state.stamp = t0 + Duration{1100};
  upstream.state.our_outpost_hp = 600;
  const WorldState trend = model.snapshot(t0 + Duration{1100});
  CHECK(trend.our_outpost_trend.hp_delta_1s == -400);

  upstream.state.stamp = t0 + Duration{2700};
  upstream.state.our_outpost_hp = 600;
  const WorldState settled = model.snapshot(t0 + Duration{2700});
  CHECK(!settled.our_outpost_trend.under_attack);

  upstream.state.stamp = t0 + Duration{2800};
  upstream.state.our_outpost_hp = 600;
  upstream.state.game_status = GameStatus::kPreparation;
  const WorldState reset = model.snapshot(t0 + Duration{2800});
  CHECK(reset.our_outpost_trend.hp_delta_1s == 0);
  CHECK(!reset.our_outpost_trend.under_attack);
}

void test_navigation_sink() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;

  WorldModel model(upstream, odometry, navigation,
                   WorldTimeouts{Duration{100}, Duration{50}, Duration{100}});
  const Point2D goal{1.5, 2.5, 0.0};
  navigation.send_goal(goal);
  CHECK(navigation.goal_sent);
  CHECK(navigation.last_goal.x == 1.5);
  navigation.cancel_goal();
  CHECK(navigation.canceled);
  (void)model;
}

void test_engagement_ignores_outpost_fire() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_owner_model(&upstream, &odometry, &navigation);
  upstream.state.self_hp = 400;
  upstream.state.self_ammo = 200;

  const WorldState initial = model.snapshot(t0);
  CHECK(!initial.engagement.engaged);

  // 非 Outpost 任务下开火 -> 进入交战。
  upstream.state.stamp = t0 + Duration{100};
  upstream.state.self_ammo = 190;
  const WorldState fired = model.snapshot(t0 + Duration{100}, true);
  CHECK(fired.engagement.engaged);

  // 5 s 内无新交战事件 -> 退出交战。
  upstream.state.stamp = t0 + Duration{5200};
  const WorldState cleared = model.snapshot(t0 + Duration{5200}, true);
  CHECK(!cleared.engagement.engaged);

  // Outpost 任务下开火拆前哨 -> 不算交战。
  upstream.state.stamp = t0 + Duration{5300};
  upstream.state.self_ammo = 180;
  const WorldState outpost_fire = model.snapshot(t0 + Duration{5300}, false);
  CHECK(!outpost_fire.engagement.engaged);

  // Outpost 任务下被击 -> 仍然算交战。
  upstream.state.stamp = t0 + Duration{5400};
  upstream.state.self_hp = 380;
  const WorldState hit = model.snapshot(t0 + Duration{5400}, false);
  CHECK(hit.engagement.engaged);
}

void test_advantage_micro_time_and_filter() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_owner_model(&upstream, &odometry, &navigation);
  upstream.state.self_hp = 400;
  upstream.state.self_ammo = 200;

  const WorldState initial = model.snapshot(t0);
  CHECK(initial.advantage.valid);
  CHECK(initial.advantage.value > 0.0);
  CHECK(initial.advantage.time_bonus > 0.0);
  CHECK(initial.advantage.micro == 0.0);

  upstream.state.stamp = t0 + Duration{1000};
  upstream.state.self_hp = 200;
  const WorldState hit = model.snapshot(t0 + Duration{1000});
  CHECK(hit.advantage.micro < 0.0);
  CHECK(hit.advantage.value < initial.advantage.value);

  upstream.state.stamp = t0 + Duration{2000};
  upstream.state.self_hp = 0;
  const WorldState dead = model.snapshot(t0 + Duration{2000});
  CHECK(dead.advantage.micro < hit.advantage.micro);

  upstream.state.stamp = t0 + Duration{3000};
  upstream.state.self_hp = 40;
  const WorldState revived = model.snapshot(t0 + Duration{3000});
  CHECK(revived.advantage.micro >= dead.advantage.micro);

  upstream.state.stamp = t0 + Duration{300000};
  upstream.state.self_hp = 400;
  const WorldState late = model.snapshot(t0 + Duration{300000});
  CHECK(late.advantage.time_bonus == 0.0);
}

WorldModel make_safety_model(FakeUpstream* upstream, FakeOdometry* odometry,
                             FakeNavigation* navigation, const HpSafetyConfig& safety,
                             AdvantageConfig advantage = {}) {
  const TimePoint t0{};
  upstream->state.stamp = t0;
  upstream->state.valid = true;
  upstream->state.game_status = GameStatus::kRunning;
  upstream->state.self_hp = 400;
  upstream->state.self_ammo = 200;
  odometry->state.stamp = t0;
  odometry->state.valid = true;
  navigation->state.stamp = t0;
  navigation->state.valid = true;
  return WorldModel(*upstream, *odometry, *navigation,
                    WorldTimeouts{Duration{10000}, Duration{10000}, Duration{10000}}, advantage,
                    safety);
}

// 宏观项：满血时按弹药线性扣分；filter_tau=0 时 value 直接等于 raw。
void test_hp_safety_macro_ammo_penalty() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  HpSafetyConfig safety;
  safety.ammo_ref = 100.0;
  safety.ammo_weight = 0.5;
  safety.filter_tau_s = 0.0;
  safety.advantage_weight = 0.0;
  WorldModel model = make_safety_model(&upstream, &odometry, &navigation, safety);

  const WorldState full = model.snapshot(t0);
  CHECK(full.hp_safety.valid);
  CHECK(std::fabs(full.hp_safety.macro - 1.0) < 1e-9);
  CHECK(std::fabs(full.hp_safety.micro) < 1e-9);
  CHECK(std::fabs(full.hp_safety.value - 1.0) < 1e-9);

  upstream.state.stamp = t0 + Duration{100};
  upstream.state.self_ammo = 50;
  const WorldState half_ammo = model.snapshot(t0 + Duration{100});
  CHECK(std::fabs(half_ammo.hp_safety.macro - 0.75) < 1e-9);
  CHECK(std::fabs(half_ammo.hp_safety.value - 0.75) < 1e-9);

  upstream.state.stamp = t0 + Duration{200};
  upstream.state.self_ammo = 0;
  const WorldState empty_ammo = model.snapshot(t0 + Duration{200});
  CHECK(std::fabs(empty_ammo.hp_safety.macro - 0.5) < 1e-9);
}

// 同样 100 点伤害：短时间集中受击的安全度明显低于长时间分散受击。
void test_hp_safety_burst_lower_than_spread() {
  const TimePoint t0{};
  HpSafetyConfig safety;
  safety.burst_tau_s = 1.0;
  safety.burst_gain = 8.0;
  safety.micro_weight = 1.0;
  safety.filter_tau_s = 0.0;
  safety.advantage_weight = 0.0;

  FakeUpstream burst_upstream;
  FakeOdometry burst_odometry;
  FakeNavigation burst_navigation;
  WorldModel burst_model =
      make_safety_model(&burst_upstream, &burst_odometry, &burst_navigation, safety);
  burst_model.snapshot(t0);
  for (int i = 1; i <= 10; ++i) {
    const TimePoint t = t0 + Duration{i * 100};
    burst_upstream.state.stamp = t;
    burst_upstream.state.self_hp = 400 - i * 10;
    burst_model.snapshot(t);
  }
  burst_upstream.state.stamp = t0 + Duration{1000};
  const WorldState burst = burst_model.snapshot(t0 + Duration{1000});

  FakeUpstream spread_upstream;
  FakeOdometry spread_odometry;
  FakeNavigation spread_navigation;
  WorldModel spread_model =
      make_safety_model(&spread_upstream, &spread_odometry, &spread_navigation, safety);
  spread_model.snapshot(t0);
  for (int i = 1; i <= 10; ++i) {
    const TimePoint t = t0 + Duration{i * 1000};
    spread_upstream.state.stamp = t;
    spread_upstream.state.self_hp = 400 - i * 10;
    spread_model.snapshot(t);
  }
  spread_upstream.state.stamp = t0 + Duration{10000};
  const WorldState spread = spread_model.snapshot(t0 + Duration{10000});

  CHECK(burst.hp_safety.micro > spread.hp_safety.micro);
  CHECK(burst.hp_safety.value < spread.hp_safety.value);
  CHECK(std::fabs(burst.hp_safety.macro - spread.hp_safety.macro) < 1e-9);
}

// 微观项只在血量回满时清零：阵亡、重生、部分回血都不清。
void test_hp_safety_micro_only_clears_at_full_hp() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  HpSafetyConfig safety;
  safety.filter_tau_s = 0.0;
  WorldModel model = make_safety_model(&upstream, &odometry, &navigation, safety);
  model.snapshot(t0);

  upstream.state.stamp = t0 + Duration{100};
  upstream.state.self_hp = 380;
  const WorldState hit = model.snapshot(t0 + Duration{100});
  CHECK(hit.hp_safety.micro > 0.0);

  upstream.state.stamp = t0 + Duration{200};
  upstream.state.self_hp = 0;
  const WorldState dead = model.snapshot(t0 + Duration{200});
  CHECK(dead.hp_safety.micro > hit.hp_safety.micro);

  upstream.state.stamp = t0 + Duration{300};
  upstream.state.self_hp = 40;
  const WorldState revived = model.snapshot(t0 + Duration{300});
  CHECK(std::fabs(revived.hp_safety.micro - dead.hp_safety.micro) < 1e-9);

  upstream.state.stamp = t0 + Duration{400};
  upstream.state.self_hp = 400;
  const WorldState full = model.snapshot(t0 + Duration{400});
  CHECK(std::fabs(full.hp_safety.micro) < 1e-9);
  CHECK(std::fabs(full.hp_safety.value - 1.0) < 1e-9);
}

void test_hp_safety_resets_outside_match() {
  const TimePoint t0{};
  FakeUpstream upstream;
  FakeOdometry odometry;
  FakeNavigation navigation;
  WorldModel model = make_safety_model(&upstream, &odometry, &navigation, HpSafetyConfig{});
  upstream.state.self_hp = 380;
  const WorldState hit = model.snapshot(t0);
  CHECK(hit.hp_safety.valid);

  upstream.state.stamp = t0 + Duration{100};
  upstream.state.game_status = GameStatus::kPreparation;
  const WorldState reset = model.snapshot(t0 + Duration{100});
  CHECK(!reset.hp_safety.valid);
  CHECK(std::fabs(reset.hp_safety.value) < 1e-9);
}

// 优势度（宏观 + 时间补偿）抬高安全度；自身受击 micro 不重复计入。
void test_hp_safety_advantage_raises_safety() {
  const TimePoint t0{};
  AdvantageConfig neutral;
  neutral.prior = 0.0;
  neutral.base_weight = 0.0;
  neutral.outpost_weight = 0.0;
  neutral.control_weight = 0.0;
  neutral.time_bonus_initial = 0.0;
  AdvantageConfig ahead = neutral;
  ahead.prior = 0.5;
  HpSafetyConfig safety;
  safety.ammo_weight = 0.0;
  safety.advantage_weight = 0.3;
  safety.filter_tau_s = 0.0;

  FakeUpstream even_upstream;
  FakeOdometry even_odometry;
  FakeNavigation even_navigation;
  WorldModel even_model =
      make_safety_model(&even_upstream, &even_odometry, &even_navigation, safety, neutral);
  even_upstream.state.self_hp = 200;
  const WorldState even = even_model.snapshot(t0);
  CHECK(std::fabs(even.hp_safety.macro - 0.5) < 1e-9);

  FakeUpstream ahead_upstream;
  FakeOdometry ahead_odometry;
  FakeNavigation ahead_navigation;
  WorldModel ahead_model =
      make_safety_model(&ahead_upstream, &ahead_odometry, &ahead_navigation, safety, ahead);
  ahead_upstream.state.self_hp = 200;
  const WorldState leading = ahead_model.snapshot(t0);
  CHECK(std::fabs(leading.hp_safety.macro - 0.65) < 1e-9);
  CHECK(leading.hp_safety.value > even.hp_safety.value);
}
}  // namespace

int main() {
  test_fresh_inputs();
  test_timeout_marks_invalid();
  test_unavailable_source();
  test_outpost_owner_rebuild_toggles();
  test_outpost_owner_temporary_lag_keeps_toggle();
  test_outpost_owner_full_control_corrects();
  test_outpost_owner_resets_outside_match();
  test_outpost_hp_trend_and_attack_flag();
  test_navigation_sink();
  test_engagement_ignores_outpost_fire();
  test_advantage_micro_time_and_filter();
  test_hp_safety_macro_ammo_penalty();
  test_hp_safety_burst_lower_than_spread();
  test_hp_safety_micro_only_clears_at_full_hp();
  test_hp_safety_resets_outside_match();
  test_hp_safety_advantage_raises_safety();
  if (g_failures == 0) {
    std::printf("all core world_model tests passed\n");
    return 0;
  }
  std::printf("%d checks failed\n", g_failures);
  return 1;
}
