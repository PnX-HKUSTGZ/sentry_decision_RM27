# Contract checks for the bidirectional left-tunnel prelude.
from __future__ import annotations

import unittest

from sentry_arena.tunnel import TunnelPrelude


def _follow(prelude: TunnelPrelude, start: tuple[float, float],
            goal: tuple[float, float]) -> tuple[float, float]:
    sentry = {"x": start[0], "y": start[1], "alive": True, "transform_progress": 1.0}
    for _ in range(300):
        action = prelude.step(sentry, goal, 1)
        if action is None:
            break
        dx, dy = action["move"]
        sentry["x"] += dx * 0.3
        sentry["y"] += dy * 0.3
        sentry["transform_progress"] = 1.0
    return sentry["x"], sentry["y"]


class TunnelContractTest(unittest.TestCase):
    def test_base_supply_starts_tunnel_to_highland(self) -> None:
        prelude = TunnelPrelude()
        x, y = _follow(prelude, (1.697, 12.592), (12.167, 3.702))
        self.assertAlmostEqual(x, 12.65, places=1)
        self.assertAlmostEqual(y, 12.45, places=1)
        self.assertEqual(prelude.mode, "out")
        self.assertTrue(prelude.done)

    def test_central_highland_does_not_restart_tunnel(self) -> None:
        prelude = TunnelPrelude()
        action = prelude.step(
            {"x": 10.70, "y": 10.61, "alive": True, "transform_progress": 1.0},
            (12.167, 3.702), 1)
        self.assertIsNone(action)
        self.assertFalse(prelude.active)

    def test_return_from_own_outpost_buff_uses_tunnel(self) -> None:
        # The highland-exit staging point is the own outpost buff.  It must
        # count as the high side of the return tunnel, not central highland.
        prelude = TunnelPrelude()
        x, y = _follow(prelude, (11.461, 11.334), (1.697, 12.592))
        self.assertEqual(prelude.mode, "back")
        self.assertTrue(prelude.done)
        self.assertAlmostEqual(x, 8.90, delta=0.5)
        self.assertAlmostEqual(y, 11.35, delta=0.5)

    def test_return_from_staging_starts_west_of_staging(self) -> None:
        # staging (11.461, 11.334) 的最近入洞航点是东侧的 (12.65, 12.45)；
        # 这会让哨兵先往东折返，应该直接选西侧航点。
        prelude = TunnelPrelude()
        action = prelude.step(
            {"x": 11.461, "y": 11.334, "alive": True, "transform_progress": 1.0},
            (1.697, 12.592), 5)
        self.assertEqual(prelude.mode, "back")
        self.assertIsNotNone(action)
        # 必须选折叠段之前的 (10.60, 13.65)，不能跳到洞另一侧的 (9.32, 11.70)。
        self.assertEqual(prelude._route()[prelude.index], (10.60, 13.65, False))

    def test_weak_base_center_goal_stays_on_red_side(self) -> None:
        # The respawn/weak-base goal has low y but is west of the red-side
        # boundary.  It must not be mistaken for a highland goal.
        prelude = TunnelPrelude()
        action = prelude.step(
            {"x": 5.4, "y": 13.3, "alive": True, "transform_progress": 1.0},
            (1.55, 6.15), 5)
        self.assertIsNone(action)
        self.assertFalse(prelude.active)

    def test_return_from_north_of_mouth_starts_at_nearest_waypoint(self) -> None:
        prelude = TunnelPrelude()
        action = prelude.step(
            {"x": 11.46, "y": 12.97, "alive": True, "transform_progress": 1.0},
            (1.697, 12.592), 5)
        self.assertIsNotNone(action)
        self.assertEqual(prelude.mode, "back")
        self.assertGreaterEqual(prelude.index, 2)

    def test_outbound_then_return_then_outbound_again(self) -> None:
        prelude = TunnelPrelude()
        x, y = _follow(prelude, (8.90, 11.35), (12.0, 4.0))
        self.assertAlmostEqual(x, 12.59, places=1)
        self.assertAlmostEqual(y, 12.74, places=1)
        self.assertEqual(prelude.mode, "out")
        self.assertTrue(prelude.done)

        x, y = _follow(prelude, (12.65, 12.45), (1.697, 12.592))
        self.assertAlmostEqual(x, 8.99, places=1)
        self.assertAlmostEqual(y, 11.49, places=1)
        self.assertEqual(prelude.mode, "back")
        self.assertTrue(prelude.done)

        # The old implementation stayed done forever and never used the tunnel
        # again.  A new highland goal must re-arm the outbound route.
        x, y = _follow(prelude, (8.90, 11.35), (12.0, 4.0))
        self.assertAlmostEqual(x, 12.59, places=1)
        self.assertAlmostEqual(y, 12.74, places=1)
        self.assertEqual(prelude.mode, "out")


if __name__ == "__main__":
    unittest.main()
