# Contract checks for the Arena adapter: the C++ strategy layer owns
# navigation, economy, posture and task decisions.  The baseline policy may
# only provide low-level gimbal aim/pitch/fire.
from __future__ import annotations

import unittest

from sentry_arena.executor import Executor


class _SDK:
    @staticmethod
    def nearest_enemy(_sentry, _obs):
        return None

    @staticmethod
    def navigate(robot, point, _arena):
        dx, dy = point[0] - robot["x"], point[1] - robot["y"]
        gap = (dx * dx + dy * dy) ** 0.5 or 1.0
        return (dx / gap, dy / gap)


def _obs() -> dict:
    return {
        "time": 10.0,
        "team": "red",
        "robots": [
            {"slot": 7, "x": 5.0, "y": 5.0, "alive": True, "aim": 0.0, "pitch": 0.0}
        ],
        "bases": {"red": {"x": 1.7, "y": 12.6}},
        "zones": {},
        "outposts": {"blue": {"hp": 1000}},
        "arena": {},
    }


class ExecutorContractTest(unittest.TestCase):
    def test_baseline_economy_movement_and_posture_cannot_leak(self) -> None:
        baseline = {
            "move": [0.7, 0.7],
            "heading": 1.2,
            "power": 200,
            "aim": 1.0,
            "pitch": 0.1,
            "fire": True,
            "posture": "attack",
            "posture_enhanced": True,
            "buy_ammo": {"amount": 100, "remote": True},
            "revive": True,
            "remote_heal": True,
        }
        decision = {
            "task": {"id": "Scan"},
            "task_state": 2,
            "nav_goal": None,
            "nav_action": "cancel",
            "posture": "defense",
            "actions": [],
        }
        action, _ = Executor(_SDK()).act(_obs(), decision, baseline)
        self.assertEqual(action["move"], [0.0, 0.0])
        self.assertTrue(action["brake"])
        self.assertEqual(action["aim"], 1.0)
        self.assertEqual(action["pitch"], 0.1)
        self.assertTrue(action["fire"])
        self.assertEqual(action["posture"], "defense")
        self.assertNotIn("buy_ammo", action)
        self.assertNotIn("revive", action)
        self.assertNotIn("remote_heal", action)

    def test_fire_is_only_allowed_in_outpost_and_scan(self) -> None:
        baseline = {"aim": 1.0, "pitch": 0.1, "fire": True}
        for task, allowed in (("Navigate", False), ("Heal", False),
                              ("Respawn", False), ("Scan", True),
                              ("Outpost", True)):
            decision = {
                "task": {"id": task},
                "task_state": 3 if task == "Outpost" else 2 if task == "Scan" else 1,
                "nav_goal": None,
                "nav_action": "cancel",
                "actions": [],
            }
            action, _ = Executor(_SDK()).act(_obs(), decision, baseline)
            self.assertEqual(action["fire"], allowed, task)

    def test_supply_exit_stages_south_before_field_goal(self) -> None:
        obs = _obs()
        obs["robots"] = [{"slot": 7, "id": "red-7", "x": 1.5, "y": 11.9, "alive": True,
                          "aim": 0.0, "pitch": 0.0}]
        # 原始 Arena zones 用 {red_supply: {occupants: [...]}} 表示占区。
        obs["zones"] = {"red_supply": {"occupants": ["red-7"]}}
        decision = {
            "task_state": 1,
            "nav_goal": {"x": 17.5, "y": 6.0},
            "nav_action": "navigate",
            "posture": "move",
            "actions": [],
        }
        action, _ = Executor(_SDK()).act(obs, decision)
        # 直接出库会蹭 red_kerb_2 的拐角，先向南侧缺口 (2.55, 10.15) 走。
        self.assertGreater(action["move"][0], 0.2)
        self.assertLess(action["move"][1], -0.5)

    def test_invulnerable_respawn_never_defends(self) -> None:
        obs = _obs()
        obs["robots"] = [{"slot": 7, "x": 5.0, "y": 5.0, "alive": True, "invulnerable": True,
                          "hp": 40, "aim": 0.0, "pitch": 0.0}]
        for task, state, expected in (("Navigate", 1, "move"), ("Scan", 2, "attack")):
            decision = {"task": {"id": task}, "task_state": state, "nav_goal": None,
                        "nav_action": "cancel", "posture": "defense", "actions": []}
            action, _ = Executor(_SDK()).act(obs, decision)
            self.assertEqual(action["posture"], expected, task)

    def test_pinned_drive_escapes_perpendicular(self) -> None:
        def drive(_sentry, _goal, _obs, _memory, tolerance=0.15):  # noqa: ANN001
            return {"move": (0.0, 0.35)}  # 速度非零、位移为零的墙角抖动

        obs = _obs()
        obs["robots"] = [{"slot": 7, "x": 3.11, "y": 10.95, "alive": True, "aim": 0.0, "pitch": 0.0}]
        decision = {
            "task_state": 1,
            "nav_goal": {"x": 17.5, "y": 6.0},
            "nav_action": "navigate",
            "posture": "move",
            "actions": [],
        }
        executor = Executor(_SDK(), drive_fn=drive)
        move = (0.0, 0.35)
        for step in range(40):  # 3 s 没有位移后应侧向脱离
            obs["time"] = 10.0 + step * 0.1
            action, _ = executor.act(obs, decision)
            move = action["move"]
        self.assertGreater(abs(move[0]), 0.3, move)

    def test_pinned_escape_avoids_obstacle_on_one_side(self) -> None:
        def drive(_sentry, _goal, _obs, _memory, tolerance=0.15):  # noqa: ANN001
            return {"move": (0.35, 0.0)}

        obs = _obs()
        obs["arena"] = {
            "width": 28.0,
            "height": 15.0,
            "obstacles": [{"x": 2.5, "y": 11.5, "w": 3.0, "h": 1.5}],
        }
        obs["robots"] = [{"slot": 7, "x": 3.11, "y": 10.95, "alive": True,
                          "aim": 0.0, "pitch": 0.0}]
        decision = {
            "task_state": 1,
            "nav_goal": {"x": 17.5, "y": 6.0},
            "nav_action": "navigate",
            "posture": "move",
            "actions": [],
        }
        executor = Executor(_SDK(), drive_fn=drive)
        move = (0.0, 0.0)
        for step in range(40):
            obs["time"] = 10.0 + step * 0.1
            action, _ = executor.act(obs, decision)
            move = action["move"]
        # 北侧被障碍挡住，应改走南侧，而不是按原符号继续顶墙。
        self.assertLess(move[0], -0.3, move)
        self.assertLess(move[1], -0.1, move)

    def test_tunnel_first_leg_uses_arena_router(self) -> None:
        obs = _obs()
        obs["arena"] = {"width": 28.0, "height": 15.0, "obstacles": []}
        obs["robots"] = [{"slot": 7, "id": "red-7", "x": 7.9, "y": 14.3,
                          "alive": True, "aim": 0.0, "pitch": 0.0}]
        obs["outposts"] = {"blue": {"hp": 1000, "x": 17.5, "y": 6.0}}
        decision = {
            "task_state": 5,
            "nav_goal": {"x": 11.461, "y": 11.334},
            "nav_action": "navigate",
            "posture": "move",
            "actions": [],
        }
        executor = Executor(_SDK(), drive_fn=lambda *_args, **_kwargs: {"move": (-1.0, 0.0)})
        action, _ = executor.act(obs, decision)
        # 第一段应交给 Arena waypoint 图（朝 (8.90, 11.35)），不能退回会钻起伏带的基线 drive。
        self.assertGreater(action["move"][0], 0.1, action)
        self.assertLess(action["move"][1], -0.8, action)

    def test_outpost_target_side_comes_from_task_metrics(self) -> None:
        executor = Executor(_SDK())
        obs = _obs()
        obs["outposts"] = {
            "red": {"hp": 300, "armor_open": True, "x": 9.0, "y": 7.0},
            "blue": {"hp": 500, "armor_open": True, "x": 17.0, "y": 6.0},
        }
        sentry = {"slot": 7}
        own = {"task_state": 3, "task": {"id": "Outpost",
                                         "metrics": {"outpost_side": 0.0}}}
        enemy = {"task_state": 3, "task": {"id": "Outpost",
                                            "metrics": {"outpost_side": 1.0}}}
        legacy = {"task_state": 3, "task": {"id": "Outpost"}}
        self.assertEqual(executor._target(sentry, obs, own)["x"], 9.0)
        self.assertEqual(executor._target(sentry, obs, enemy)["x"], 17.0)
        self.assertEqual(executor._target(sentry, obs, legacy)["x"], 17.0)
    def test_road_bumps_recovery_shoves_then_pushes(self) -> None:
        obs = _obs()
        obs["arena"] = {"terrain": [{"id": "red_road_bumps", "kind": "bumps",
                                      "x": 5.21, "y": 12.91, "w": 2.4, "h": 2.09}]}
        obs["robots"] = [{"slot": 7, "id": "red-7", "x": 6.87, "y": 13.3,
                          "alive": True, "aim": 0.0, "pitch": 0.0, "power_limit": 50}]
        decision = {"task": {"id": "Heal"}, "task_state": 5,
                    "nav_goal": {"x": 1.697, "y": 12.592}, "nav_action": "send",
                    "posture": "defense", "actions": []}
        executor = Executor(_SDK())
        moves = []
        for step in range(45):
            obs["time"] = 10.0 + step * 0.1
            action, _ = executor.act(obs, decision)
            moves.append(tuple(round(v, 3) for v in action["move"]))
        # 2.5 s 内没有靠近目标：先向路沿（-y）短推 0.6 s，再朝己方基地
        # 方向（-x）全功率爬坡。实测只有这个方向能爬出凹槽。
        self.assertIn((0.0, -0.9), moves, moves)
        self.assertIn((-0.9, 0.0), moves, moves)
        self.assertLess(moves.index((0.0, -0.9)), moves.index((-0.9, 0.0)))

    def test_road_bumps_recovery_leaves_a_moving_sentry_alone(self) -> None:
        obs = _obs()
        obs["arena"] = {"terrain": [{"id": "red_road_bumps", "kind": "bumps",
                                      "x": 5.21, "y": 12.91, "w": 2.4, "h": 2.09}]}
        executor = Executor(_SDK())
        for step in range(45):
            obs["time"] = 10.0 + step * 0.1
            obs["robots"] = [{"slot": 7, "id": "red-7", "x": 7.5 - step * 0.02,
                              "y": 13.3 - step * 0.005, "alive": True, "aim": 0.0,
                              "pitch": 0.0}]
            action, _ = executor.act(obs, {"task": {"id": "Heal"}, "task_state": 5,
                                           "nav_goal": {"x": 1.697, "y": 12.592},
                                           "nav_action": "send", "actions": []})
            self.assertNotEqual(action["move"], [0.0, -0.9])
            self.assertNotEqual(action["move"], [-0.9, 0.0])

    def test_stationary_sentry_spins_hull(self) -> None:
        decision = {
            "task_state": 3,
            "nav_goal": None,
            "nav_action": "cancel",
            "posture": "attack",
            "actions": [],
        }
        action, _ = Executor(_SDK()).act(_obs(), decision)
        self.assertEqual(action["yaw_rate"], 10.0)
        self.assertEqual(action["move"], [0.0, 0.0])
        self.assertNotIn("heading", action)

    def test_moving_sentry_spins_hull(self) -> None:
        executor = Executor(_SDK())
        executor.drive_fn = lambda *_args, **_kwargs: {"move": (1.0, 0.0)}
        decision = {
            "task_state": 1,
            "nav_goal": {"x": 15.0, "y": 5.0},
            "nav_action": "send",
            "actions": [],
        }
        action, _ = executor.act(_obs(), decision)
        # 2027 哨兵移动时也保持小陀螺；只有折叠过隧道时关闭。
        self.assertEqual(action["yaw_rate"], 10.0)

    def test_scan_without_aim_falls_back_to_defense(self) -> None:
        executor = Executor(_SDK())
        action = executor._posture(
            {"alive": True, "posture": "attack", "posture_enhanced": True},
            {"posture": "attack", "posture_enhanced": True, "task": {"id": "Scan"}},
            10.0,
        )
        self.assertEqual(action["posture"], "defense")
        self.assertFalse(action["posture_enhanced"])

    def test_scan_with_aim_keeps_enhanced_attack(self) -> None:
        executor = Executor(_SDK())
        executor.aim_aligned = True
        action = executor._posture(
            {"alive": True, "posture": "defense", "posture_enhanced": False},
            {"posture": "attack", "posture_enhanced": True, "task": {"id": "Scan"}},
            10.0,
        )
        self.assertEqual(action["posture"], "attack")
        self.assertTrue(action["posture_enhanced"])

    def test_highland_recovery_stages_west_before_tunnel(self) -> None:
        executor = Executor(_SDK())
        obs = _obs()
        obs["robots"][0].update(x=13.6, y=7.6)
        goal = (1.697, 12.592)
        self.assertEqual(executor._highland_exit_goal(obs["robots"][0], obs, goal),
                         (11.461, 11.334))
        obs["robots"][0].update(x=11.461, y=11.334)
        self.assertEqual(executor._highland_exit_goal(obs["robots"][0], obs, goal), goal)

    def test_remote_action_kinds_are_not_synthesized(self) -> None:
        decision = {
            "task_state": 1,
            "nav_goal": None,
            "nav_action": "cancel",
            "actions": [
                {"kind": 4, "value": 1},
                {"kind": 5, "value": 1},
                {"kind": 1, "value": 100},
            ],
        }
        action, _ = Executor(_SDK()).act(_obs(), decision)
        self.assertEqual(action.get("buy_ammo"), {"amount": 100, "remote": False})
        self.assertNotIn("remote_heal", action)

    def test_cancel_stops_even_with_a_stale_goal(self) -> None:
        decision = {
            "task_state": 1,
            "nav_goal": {"x": 15.0, "y": 3.0},
            "nav_action": "cancel",
            "actions": [],
        }
        action, _ = Executor(_SDK()).act(_obs(), decision)
        self.assertEqual(action["move"], [0.0, 0.0])
        self.assertTrue(action["brake"])


if __name__ == "__main__":
    unittest.main()
