#pragma once

#include <map>
#include <optional>
#include <string>
#include <vector>

#include "sentry_decision_core/task_policy.hpp"

namespace sentry_decision {

// 2027 utility baseline：先做可行性过滤，再对 TaskCall 打分。
// 战略优先级用权重/惩罚表达，不引入 TacticalMode；硬门限只用于非法/不可执行候选。
class UtilityTaskPolicy : public TaskPolicy {
 public:
  explicit UtilityTaskPolicy(const PolicyConfig& config);

  TaskPlan decide(const WorldState& world, const std::optional<TaskSnapshot>& active_task,
                  const HistoryView& history) const override;

 private:
  struct Candidate {
    TaskCall call;
    double score = 0.0;
    std::string reason;
  };

  struct Context {
    bool own_full = false;
    bool own_temp = false;
    bool own_lost = false;
    bool enemy_full = false;
    bool enemy_temp = false;
    bool enemy_lost = false;
    bool own_alive = false;
    bool enemy_alive = false;
    bool own_under_attack = false;
    bool enemy_under_attack = false;
    double own_hp_ratio = 0.0;
    double enemy_hp_ratio = 0.0;
    double own_risk = 0.0;
    double own_attack = 0.0;
    double enemy_attack = 0.0;
    double enemy_convert = 0.0;
    double enemy_hold = 0.0;
    double own_hold = 0.0;
    bool engaged = false;
    double advantage = 0.0;
  };

  Context make_context(const WorldState& world) const;
  std::vector<Candidate> candidates(const WorldState& world, const Context& context) const;
  void add_navigate_candidates(const WorldState& world, const Context& context,
                               std::vector<Candidate>* out) const;
  void add_heal_candidates(const WorldState& world, const Context& context,
                           std::vector<Candidate>* out) const;
  void add_outpost_candidates(const WorldState& world, const Context& context,
                              std::vector<Candidate>* out) const;
  void add_scan_candidate(const WorldState& world, const Context& context,
                          std::vector<Candidate>* out) const;

  double score_navigate(const WorldState& world, const Context& context, const std::string& point,
                        const TaskCall& call) const;
  double score_heal(const WorldState& world, const Context& context, const std::string& point,
                    const TaskCall& call) const;
  double score_outpost(const WorldState& world, const Context& context, Side side,
                       const TaskCall& call) const;
  double score_scan(const WorldState& world, const Context& context, const TaskCall& call) const;

  bool valid_point(const std::string& name) const;
  bool at_point(const WorldState& world, const std::string& name, double radius) const;
  bool inside_area(const WorldState& world, const std::string& name) const;
  bool near_any_strike(const WorldState& world, Side side) const;
  double nearest_strike_distance(const WorldState& world, Side side) const;
  bool free_supply_ammo_pending(const WorldState& world) const;
  // 软阈值（nav.ammo_soft_low）：低于它才产生弹药压力，参与回血/补给目的地打分。
  double soft_low_ammo() const;
  double ammo_pressure(const WorldState& world) const;
  int unclaimed_supply_batches(const WorldState& world) const;
  // 是否处于需要回血/补给的“危险”状态：与 Heal 候选同一判定。
  bool self_needs_heal(const WorldState& world) const;
  // 以双方前哨增益点中点的 x 作为半场分界；具体哪一侧是己方由 own 点决定。
  bool in_own_half(const WorldState& world) const;
  // 金币、整场兑弹上限都允许时，才在前哨增益点本地买弹。
  bool can_buy_local_ammo(const WorldState& world) const;
  // 自身血量安全度（0..1，越小越危险）。直接取 WorldModel 的结果；
  // 手写 WorldState 的单测里退回血量比例，保持旧行为。
  double self_safety(const WorldState& world) const;
  double self_safety_need(const WorldState& world) const;
  // 安全度低于 safety_consider 的程度（0..1），用于占点/深入惩罚。
  double self_safety_danger(const WorldState& world) const;
  bool is_gain_point(const std::string& name) const;
  bool is_highland(const std::string& name) const;
  bool is_buff(const std::string& name) const;
  double distance_to(const WorldState& world, const std::string& name) const;
  double travel_cost(const WorldState& world, const std::string& name) const;
  double point_weight(const std::string& name) const;
  double outpost_hp_ratio(int hp) const;

  const PolicyConfig& config_;
  double safe_hp_ratio_ = 0.55;
  double low_hp_ratio_ = 0.35;
  double critical_hp_ratio_ = 0.5;
  double attack_radius_ = 0.65;
  double travel_weight_ = 0.06;
  double switch_penalty_ = 0.35;
  double continue_bonus_ = 0.55;
  double last_call_bonus_ = 0.15;
  // 2027 进攻性调参：由 runtime 状态 + 点位权重控制，不在 policy 内保存历史。
  double outpost_attack_after_s_ = 0.0;
  double outpost_early_penalty_ = 0.0;
  double outpost_early_distance_min_ = 0.5;
  double outpost_calm_bonus_ = 0.0;
  double outpost_low_hp_bonus_ = 0.0;
  double outpost_low_hp_ratio_ = 0.35;
  double advantage_prior_ = 0.0;
  double advantage_base_weight_ = 0.0;
  double advantage_outpost_weight_ = 0.0;
  double advantage_control_weight_ = 0.0;
  double strike_hold_bonus_ = 1.2;      // 到达打击点后优先开火，而不是在同区换位
  double gain_hold_bonus_ = 2.0;        // 已在增益区时 Outpost/Scan 共用的驻留加成
  double engaged_scan_bonus_ = 2.5;     // 交战中从 Outpost 切到 Scan
  double strike_low_hp_penalty_ = 1.5;  // 低血时不要继续占射击位
  double strike_low_ammo_penalty_ = 1.0;  // 低弹时不要继续占射击位
  double safety_consider_ = 0.5;          // 低于它就生成回血候选并开始扣占点分
  double safety_critical_ = 0.3;          // 低于它只保留 Heal 候选
  double safety_weight_ = 1.0;            // 安全度缺口在回血/回城分里的权重
  double safety_risk_weight_ = 0.7;       // 敌方半场导航按低安全度扣分的上限
  double base_free_batch_weight_ = 0.0;   // 每批未领取免费弹对回基地补给的吸引
  double buff_local_buy_weight_ = 0.0;  // 前哨增益点本地买弹的吸引（按弹药压力）
  double buff_local_buy_batch_discount_ = 0.5;  // 免费批次对本地买弹吸引的折扣
  double own_half_return_ammo_weight_ = 12.0;  // 己方半场安全低弹时回基地的弹药压力权重
  std::map<std::string, double> point_weight_;
};

}  // namespace sentry_decision
