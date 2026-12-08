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
