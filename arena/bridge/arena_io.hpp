#pragma once

#include <nlohmann/json.hpp>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "sentry_decision_core/io.hpp"
#include "sentry_decision_core/referee_protocol.hpp"
#include "sentry_decision_core/world_state.hpp"

namespace sentry_arena {

using nlohmann::json;
using sentry_decision::NavState;
using sentry_decision::OutpostControl;
using sentry_decision::Point2D;
using sentry_decision::SelfState;
using sentry_decision::TimePoint;
using sentry_decision::Twist;
using sentry_decision::UpstreamState;

struct ArenaEvent {
  std::string id;
  std::string type;
  std::string robot;
  int amount = 0;
  bool remote = false;
};

struct ArenaObservation {
  int version = 0;
  double time = 0.0;
  double remaining = 0.0;
  std::string status;
  std::string team;

  struct Self {
    std::string id;
    double x = 0.0;
    double y = 0.0;
    double vx = 0.0;
    double vy = 0.0;
    int hp = 0;
    int ammo = 0;
    bool alive = false;
    bool invulnerable = false;
    double heat = 0.0;
    double max_heat = 0.0;
    double respawn_required = 0.0;
    double respawn_progress = 0.0;
  } self;

  struct Economy {
    int coins = 0;
    int purchased_17 = 0;
    int purchased_42 = 0;
  } economy;

  struct Structures {
    int own_base_hp = 0;
    int enemy_base_hp = 0;
    int own_outpost_hp = 0;
    int enemy_outpost_hp = 0;
  } structures;

  std::string our_outpost_control = "not_owned";
  std::string enemy_outpost_control = "not_owned";

  struct Zones {
    bool own_supply = false;
    bool own_base = false;
    bool own_outpost = false;
    bool enemy_outpost = false;
  } zones;

  std::vector<ArenaEvent> events;
};

ArenaObservation parse_observation(const json& value);

// Arena 的裁判视图 -> core 的 UpstreamState。
// 关键点：Arena 的 purchased_17 是全队共享上限，而 core 的
// info1.ammo_exchanged_local 是哨兵本地累计；这里用事件维护本地计数，
// 并在队伍上限耗尽时把本地计数饱和到 1000，避免 Resource 无限重试。
class ArenaReferee {
 public:
  void reset();
  void observe(const ArenaObservation& observation);
  UpstreamState upstream(const ArenaObservation& observation, TimePoint now) const;

 private:
  int local_ammo_ = 0;
  int remote_ammo_ = 0;
  int remote_hp_ = 0;
  double last_time_ = -1.0;
  std::set<std::string> seen_events_;
};

class ArenaUpstreamSource : public sentry_decision::UpstreamSource {
 public:
  void set(const UpstreamState& state);
  void reset();
  bool upstream(UpstreamState* out) const override;

 private:
  bool has_ = false;
  UpstreamState state_;
};

class ArenaOdometrySource : public sentry_decision::OdometrySource {
 public:
  void set(const ArenaObservation& observation, TimePoint now);
  void reset();
  bool odometry(SelfState* out) const override;

 private:
  bool has_ = false;
  SelfState state_;
};

class ArenaNavigationSink : public sentry_decision::NavigationSink {
 public:
  void set_pose(const Point2D& pose, TimePoint now);
  void set_feedback(bool reached, bool failed);
  void reset();

  void send_goal(const Point2D& goal) override;
  void cancel_goal() override;
  NavState status() const override;

  const std::optional<Point2D>& goal() const {
    return goal_;
  }

 private:
  Point2D pose_{};
  TimePoint stamp_{};
  std::optional<Point2D> goal_;
  bool reached_ = false;
  bool failed_ = false;
};

TimePoint time_point(double seconds);

}  // namespace sentry_arena
