#include "arena_io.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <utility>

namespace sentry_arena {
namespace {

double number(const json& object, const char* key, double fallback = 0.0) {
  const auto it = object.find(key);
  if (it == object.end() || it->is_null()) {
    return fallback;
  }
  try {
    return it->get<double>();
  } catch (const json::exception&) {
    return fallback;
  }
}

int integer(const json& object, const char* key, int fallback = 0) {
  const double value = number(object, key, static_cast<double>(fallback));
  return static_cast<int>(std::lround(value));
}

bool boolean(const json& object, const char* key, bool fallback = false) {
  const auto it = object.find(key);
  if (it == object.end() || it->is_null()) {
    return fallback;
  }
  try {
    return it->get<bool>();
  } catch (const json::exception&) {
    return fallback;
  }
}

std::string text(const json& object, const char* key, const char* fallback = "") {
  const auto it = object.find(key);
  if (it == object.end() || it->is_null()) {
    return fallback;
  }
  try {
    return it->get<std::string>();
  } catch (const json::exception&) {
    return fallback;
  }
}

OutpostControl parse_control(const std::string& value) {
  if (value == "own_full") {
    return OutpostControl::kOwnFull;
  }
  if (value == "own_temporary") {
    return OutpostControl::kOwnTemporary;
  }
  return OutpostControl::kNotOwned;
}

}  // namespace

TimePoint time_point(double seconds) {
  const auto duration = std::chrono::duration<double>(seconds);
  return TimePoint(std::chrono::duration_cast<sentry_decision::SteadyClock::duration>(duration));
}

ArenaObservation parse_observation(const json& value) {
  ArenaObservation observation;
  observation.version = value.value("v", 0);
  observation.time = number(value, "time");
  observation.remaining = number(value, "remaining");
  observation.status = text(value, "status", "unknown");
  observation.team = text(value, "team", "red");

  const json& self = value.at("self");
  observation.self.id = text(self, "id", "red-7");
  observation.self.x = number(self, "x");
  observation.self.y = number(self, "y");
  observation.self.vx = number(self, "vx");
  observation.self.vy = number(self, "vy");
  observation.self.hp = integer(self, "hp");
  observation.self.ammo = integer(self, "ammo");
  observation.self.alive = boolean(self, "alive");
  observation.self.invulnerable = boolean(self, "invulnerable");
  observation.self.heat = number(self, "heat");
  observation.self.max_heat = number(self, "max_heat");
  observation.self.respawn_required = number(self, "respawn_required");
  observation.self.respawn_progress = number(self, "respawn_progress");

  const json& economy = value.at("economy");
  observation.economy.coins = integer(economy, "coins");
  observation.economy.purchased_17 = integer(economy, "purchased_17");
  observation.economy.purchased_42 = integer(economy, "purchased_42");

  const json& structures = value.at("structures");
  observation.structures.own_base_hp = integer(structures, "own_base_hp");
  observation.structures.enemy_base_hp = integer(structures, "enemy_base_hp");
  observation.structures.own_outpost_hp = integer(structures, "own_outpost_hp");
  observation.structures.enemy_outpost_hp = integer(structures, "enemy_outpost_hp");

  observation.our_outpost_control = text(value, "our_outpost_control", "not_owned");
  observation.enemy_outpost_control = text(value, "enemy_outpost_control", "not_owned");

  const json& zones = value.at("zones");
  observation.zones.own_supply = boolean(zones, "own_supply");
  observation.zones.own_base = boolean(zones, "own_base");
  observation.zones.own_outpost = boolean(zones, "own_outpost");
  observation.zones.enemy_outpost = boolean(zones, "enemy_outpost");

  const auto events = value.find("events");
  if (events != value.end() && events->is_array()) {
    for (const auto& item : *events) {
      ArenaEvent event;
      event.id = text(item, "id");
      event.type = text(item, "type");
      event.robot = text(item, "robot");
      event.amount = integer(item, "amount");
      event.remote = boolean(item, "remote");
      observation.events.push_back(std::move(event));
    }
  }
  return observation;
}

void ArenaReferee::reset() {
  local_ammo_ = 0;
  remote_ammo_ = 0;
  remote_hp_ = 0;
  last_time_ = -1.0;
  seen_events_.clear();
}

void ArenaReferee::observe(const ArenaObservation& observation) {
  if (last_time_ >= 0.0 && observation.time + 0.5 < last_time_) {
    reset();
  }
  last_time_ = observation.time;

  for (const auto& event : observation.events) {
    if (event.id.empty() || !seen_events_.insert(event.id).second) {
      continue;
    }
    if (event.robot != observation.self.id) {
      continue;
    }
    if (event.type == "ammo_purchase") {
      if (event.remote) {
        remote_ammo_ = std::min(remote_ammo_ + 1, 15);
      } else {
        local_ammo_ = std::min(local_ammo_ + std::max(0, event.amount), 1000);
      }
    } else if (event.type == "remote_heal") {
      remote_hp_ = std::min(remote_hp_ + 1, 15);
    }
  }

  // 全队 17mm 上限耗尽后，让 core 看到“本地也已满”，停止 Resource 重试。
  if (observation.economy.purchased_17 >= 1000) {
    local_ammo_ = 1000;
  }
}

UpstreamState ArenaReferee::upstream(const ArenaObservation& observation, TimePoint now) const {
  UpstreamState state;
  state.stamp = now;
  state.valid = true;

  if (observation.status == "running") {
    state.game_status = sentry_decision::GameStatus::kRunning;
  } else if (observation.status == "finished") {
    state.game_status = sentry_decision::GameStatus::kSettling;
  } else if (observation.status == "ready") {
    state.game_status = sentry_decision::GameStatus::kNotStarted;
  } else {
    state.game_status = sentry_decision::GameStatus::kUnknown;
  }

  state.game_time_remaining = static_cast<int>(std::lround(observation.remaining));
  state.coins = observation.economy.coins;
  state.self_hp = observation.self.hp;
  state.self_ammo = observation.self.ammo;
  state.base_hp = observation.structures.own_base_hp;
  state.enemy_base_hp = observation.structures.enemy_base_hp;
  state.our_outpost_hp = observation.structures.own_outpost_hp;
  state.enemy_outpost_hp = observation.structures.enemy_outpost_hp;

  state.our_outpost_control = parse_control(observation.our_outpost_control);
  state.enemy_outpost_control = parse_control(observation.enemy_outpost_control);

  state.event.supply_zone_occupied = observation.zones.own_supply;
  state.event.base_buff_occupied = observation.zones.own_base;
  state.event.our_outpost_buff_status =
      state.our_outpost_control == OutpostControl::kOwnFull && state.our_outpost_hp > 0 ? 1 : 0;
  state.event.enemy_outpost_buff_status =
      state.enemy_outpost_control == OutpostControl::kOwnFull && state.enemy_outpost_hp > 0 ? 1 : 0;

  state.info1.ammo_exchanged_local = static_cast<std::uint16_t>(std::min(local_ammo_, 1000));
  state.info1.remote_ammo_exchange_count = static_cast<std::uint8_t>(remote_ammo_);
  state.info1.remote_health_exchange_count = static_cast<std::uint8_t>(remote_hp_);
  state.info1.can_free_resurrect = !observation.self.alive;
  state.info1.can_instant_resurrect = false;
  state.info1.instant_resurrect_cost = 0;

  return state;
}

void ArenaUpstreamSource::set(const UpstreamState& state) {
  state_ = state;
  has_ = true;
}

void ArenaUpstreamSource::reset() {
  has_ = false;
  state_ = UpstreamState{};
}

bool ArenaUpstreamSource::upstream(UpstreamState* out) const {
  if (!has_) {
    return false;
  }
  *out = state_;
  return true;
}

void ArenaOdometrySource::set(const ArenaObservation& observation, TimePoint now) {
  state_ = SelfState{};
  state_.stamp = now;
  state_.valid = true;
  state_.pose = Point2D{observation.self.x, observation.self.y, 0.0};
  state_.vx = observation.self.vx;
  state_.vy = observation.self.vy;
  state_.wz = 0.0;
  has_ = true;
}

void ArenaOdometrySource::reset() {
  has_ = false;
  state_ = SelfState{};
}

bool ArenaOdometrySource::odometry(SelfState* out) const {
  if (!has_) {
    return false;
  }
  *out = state_;
  return true;
}

void ArenaNavigationSink::set_pose(const Point2D& pose, TimePoint now) {
  pose_ = pose;
  stamp_ = now;
}

void ArenaNavigationSink::set_feedback(bool reached, bool failed) {
  reached_ = reached;
  failed_ = failed;
}

void ArenaNavigationSink::reset() {
  pose_ = Point2D{};
  stamp_ = TimePoint{};
  goal_.reset();
  reached_ = false;
  failed_ = false;
}

void ArenaNavigationSink::send_goal(const Point2D& goal) {
  goal_ = goal;
  reached_ = false;
  failed_ = false;
}

void ArenaNavigationSink::cancel_goal() {
  goal_.reset();
  reached_ = false;
  failed_ = false;
}

NavState ArenaNavigationSink::status() const {
  NavState state;
  state.stamp = stamp_;
  state.valid = true;
  state.pose = pose_;
  state.current_goal = goal_;
  state.reached = reached_;
  state.failed = failed_;
  return state;
}

}  // namespace sentry_arena
