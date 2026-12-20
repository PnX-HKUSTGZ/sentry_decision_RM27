#include <chrono>
#include <cstdint>
#include <iostream>
#include <memory>
#include <nlohmann/json.hpp>
#include <optional>
#include <string>

#include "arena_io.hpp"
#include "sentry_decision_bringup/config_loader.hpp"
#include "sentry_decision_bringup/runtime_config.hpp"
#include "sentry_decision_core/action_dispatcher.hpp"
#include "sentry_decision_core/logging.hpp"
#include "sentry_decision_core/nav_goal_tracker.hpp"
#include "sentry_decision_core/safety_supervisor.hpp"
#include "sentry_decision_core/task_runner.hpp"
#include "sentry_decision_core/world_model.hpp"

namespace {

using nlohmann::json;
using sentry_decision::ActionRequest;
using sentry_decision::DecisionOutput;
using sentry_decision::Duration;
using sentry_decision::TaskState;
using sentry_decision::TimePoint;

class StderrSink : public sentry_decision::LogSink {
 public:
  void write(const sentry_decision::LogRecord& record) override {
    std::cerr << "[" << sentry_decision::to_string(record.level) << "] [" << record.tag << "] "
              << record.message << std::endl;
  }
};

struct PostureCommand {
  std::string posture;
  bool enhanced = false;
};

// 粗糙版姿态优先级：低血防御 > Navigate 移动 > Outpost/Scan 进攻 > 默认防御。
// 复活保护（invulnerable）期间受伤为 0，防御姿态只会白扣功率与冷却，
// 因此保护期一律不使用 defense。
// 强化进攻还要求枪口已对准，由 executor 用 aim_aligned 再与一次。
PostureCommand posture_for(TaskState state, int hp, int ammo, int max_hp, bool invulnerable) {
  const double hp_ratio = max_hp > 0 ? static_cast<double>(hp) / max_hp : 1.0;
  if (invulnerable) {
    switch (state) {
      case TaskState::kOutpost:
      case TaskState::kScan:
        return {"attack", hp_ratio > 0.60 && ammo > 100};
      case TaskState::kNavigate:
      case TaskState::kHeal:
      case TaskState::kRespawn:
      case TaskState::kIdle:
      case TaskState::kResource:
      default:
        return {"move", false};
    }
  }
  if (hp_ratio <= 0.35) {
    return {"defense", hp_ratio <= 0.15};
  }
  switch (state) {
    case TaskState::kOutpost:
    case TaskState::kScan:
      return {"attack", hp_ratio > 0.60 && ammo > 100};
    case TaskState::kNavigate:
      return {"move", false};
    case TaskState::kHeal:
    case TaskState::kRespawn:
    case TaskState::kIdle:
    case TaskState::kResource:
    default:
      return {"defense", false};
  }
}

class Bridge {
 public:
  Bridge(const sentry_decision::PolicyConfig& config, int max_hp, Duration match_duration)
      : config_(config),
        max_hp_(max_hp),
        match_duration_(match_duration),
        safety_limits_(sentry_decision_bringup::safety_limits_from_config(&config_)),
        timeouts_(sentry_decision_bringup::timeouts_from_config(&config_)) {
    reset();
  }

  void reset() {
    referee_.reset();
    upstream_.reset();
    odometry_.reset();
    navigation_.reset();
    world_model_ = std::make_unique<sentry_decision::WorldModel>(
        upstream_, odometry_, navigation_, timeouts_,
        sentry_decision::AdvantageConfig::from_config(config_),
        sentry_decision::HpSafetyConfig::from_config(config_));
    runner_ = std::make_unique<sentry_decision::TaskRunner>(config_, max_hp_, match_duration_);
    safety_ = std::make_unique<sentry_decision::SafetySupervisor>(safety_limits_);
    dispatcher_.reset();
    nav_tracker_.reset();
  }

  json step(const json& request) {
    const sentry_arena::ArenaObservation observation =
        sentry_arena::parse_observation(request.at("obs"));
    const TimePoint now = sentry_arena::time_point(observation.time);

    referee_.observe(observation);
    upstream_.set(referee_.upstream(observation, now));
    odometry_.set(observation, now);
    navigation_.set_pose(sentry_decision::Point2D{observation.self.x, observation.self.y, 0.0},
                         now);

    const json nav = request.value("nav", json::object());
    navigation_.set_feedback(nav.value("reached", false), nav.value("failed", false));

    // 拆前哨时的开火会扣弹，但那不是与机器人交战；只在该任务之外把开火算作交战。
    const auto active = runner_->snapshot();
    const bool on_outpost = active.has_value() &&
                            active->status == sentry_decision::TaskStatus::kRunning &&
                            active->task == "Outpost";
    const sentry_decision::WorldState world = world_model_->snapshot(now, !on_outpost);
    runner_->tick(world, now);

    json last_result = nullptr;
    if (const auto result = runner_->take_result(); result.has_value()) {
      last_result = {
          {"task", result->task},
          {"status", static_cast<int>(result->status)},
          {"reason", result->reason},
          {"elapsed_ms", result->elapsed.count()},
      };
    }
    if (const auto result = runner_->take_resource_result(); result.has_value()) {
      last_result = {
          {"task", result->task},     {"status", static_cast<int>(result->status)},
          {"reason", result->reason}, {"elapsed_ms", result->elapsed.count()},
          {"resource", true},
      };
    }
    while (runner_->take_epoch().has_value()) {
    }

    DecisionOutput output;
    output.nav_goal = runner_->nav_goal();
    std::optional<ActionRequest> merged = runner_->action();
    if (!merged.has_value() || merged->kind == sentry_decision::DecisionActionKind::kNone) {
      merged = runner_->resource_action();
    }
    output.action = merged.value_or(ActionRequest{});
    output.task_state = runner_->task_state();

    const sentry_decision::SafetyResult safe = safety_->apply(world, output);

    std::string nav_action = "none";
    const auto nav_step = nav_tracker_.update(safe.output.nav_goal);
    if (nav_step.decision == sentry_decision::NavGoalTracker::Decision::kSend &&
        nav_step.goal.has_value()) {
      navigation_.send_goal(*nav_step.goal);
      nav_action = "send";
    } else if (nav_step.decision == sentry_decision::NavGoalTracker::Decision::kCancel) {
      navigation_.cancel_goal();
      nav_action = "cancel";
    }

    dispatcher_.submit(safe.output.action);
    const auto actions = dispatcher_.poll(now, &world.upstream);

    json response;
    response["now"] = observation.time;
    response["task_state"] = static_cast<int>(safe.output.task_state);
    response["nav_action"] = nav_action;
    response["nav_goal"] = safe.output.nav_goal.has_value() ? json{{"x", safe.output.nav_goal->x},
                                                                   {"y", safe.output.nav_goal->y}}
                                                            : json(nullptr);
    response["actions"] = json::array();
    for (const auto& action : actions) {
      response["actions"].push_back({
          {"kind", static_cast<int>(action.kind)},
          {"value", action.value},
          {"request_id", action.request_id},
      });
    }
    const PostureCommand posture =
        posture_for(safe.output.task_state, world.upstream.self_hp, world.upstream.self_ammo,
                    max_hp_, observation.self.invulnerable);
    response["posture"] = posture.posture;
    response["posture_enhanced"] = posture.enhanced;
    response["game_time_remaining"] = world.upstream.game_time_remaining;
    response["emergency"] = safe.emergency;
    response["reasons"] = safe.reasons;
    response["rationale"] = runner_->last_rationale();
    response["last_result"] = std::move(last_result);

    if (const auto snapshot = runner_->snapshot(); snapshot.has_value()) {
      response["task"] = {
          {"id", snapshot->task},
          {"status", static_cast<int>(snapshot->status)},
          {"state", static_cast<int>(snapshot->task_state)},
          {"phase", snapshot->phase},
          {"detail", snapshot->detail},
          {"progress", snapshot->progress},
          {"elapsed_ms", snapshot->elapsed.count()},
          {"metrics", snapshot->metrics},
      };
    } else {
      response["task"] = nullptr;
    }
    return response;
  }

 private:
  sentry_decision::PolicyConfig config_;
  int max_hp_ = 0;
  Duration match_duration_{0};
  sentry_decision::SafetyLimits safety_limits_;
  sentry_decision::WorldTimeouts timeouts_;

  sentry_arena::ArenaReferee referee_;
  sentry_arena::ArenaUpstreamSource upstream_;
  sentry_arena::ArenaOdometrySource odometry_;
  sentry_arena::ArenaNavigationSink navigation_;

  std::unique_ptr<sentry_decision::WorldModel> world_model_;
  std::unique_ptr<sentry_decision::TaskRunner> runner_;
  std::unique_ptr<sentry_decision::SafetySupervisor> safety_;
  sentry_decision::ActionDispatcher dispatcher_;
  sentry_decision::NavGoalTracker nav_tracker_;
};

}  // namespace

int main(int argc, char** argv) {
  std::string config_path = "config/profiles_arena_utility.yaml";
  double match_duration_s = -1.0;
  for (int i = 1; i < argc; ++i) {
    const std::string arg = argv[i];
    if (arg == "--config" && i + 1 < argc) {
      config_path = argv[++i];
    } else if (arg == "--match-duration" && i + 1 < argc) {
      match_duration_s = std::stod(argv[++i]);
    } else {
      std::cerr << "unknown argument: " << arg << std::endl;
      return 2;
    }
  }

  auto& logger = sentry_decision::Logger::instance();
  logger.clear_sinks();
  logger.add_short_sink(std::make_shared<StderrSink>());
  logger.set_short_min_level(sentry_decision::LogLevel::kAct);

  const sentry_decision_bringup::ConfigLoadResult loaded =
      sentry_decision_bringup::load_policy_config(config_path);
  if (!loaded.ok()) {
    std::cerr << "config load failed: " << config_path << std::endl;
    for (const auto& error : loaded.errors) {
      std::cerr << "  - " << error << std::endl;
    }
    return 1;
  }

  auto config = loaded.config;
  if (match_duration_s > 0.0) {
    config.numbers["match.duration_s"] = match_duration_s;
  }
  const auto max_hp = config.number("self.max_hp");
  const auto duration_s = config.number("match.duration_s");
  if (!max_hp.has_value() || !duration_s.has_value()) {
    std::cerr << "config needs self.max_hp and match.duration_s" << std::endl;
    return 1;
  }

  Bridge bridge(config, static_cast<int>(*max_hp),
                Duration{static_cast<std::int64_t>(*duration_s * 1000.0)});

  std::cout << R"({"ready":true,"schema":1})" << std::endl;

  std::string line;
  while (std::getline(std::cin, line)) {
    if (line.empty()) {
      continue;
    }
    try {
      const json request = json::parse(line);
      const std::string op = request.value("op", "step");
      if (op == "step") {
        std::cout << bridge.step(request).dump() << std::endl;
      } else if (op == "reset") {
        bridge.reset();
        std::cout << R"({"ok":true})" << std::endl;
      } else if (op == "close") {
        std::cout << R"({"ok":true})" << std::endl;
        return 0;
      } else {
        std::cout << json{{"error", "unknown op: " + op}}.dump() << std::endl;
      }
    } catch (const std::exception& error) {
      std::cout << json{{"error", error.what()}}.dump() << std::endl;
      return 1;
    }
  }
  return 0;
}
